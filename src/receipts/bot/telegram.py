"""Telegram bot (SPEC §8), long polling: forward a message or send `/check <text>`.

`BotCore` does the work and knows nothing about Telegram (rate limit, input limits, the pipeline,
the reply text); the handlers only read the update and send the reply. In private chats every
text or caption is checked; in groups (privacy mode on) only `/check <text>`, or `/check` sent as
a reply to the message to check. The forward date becomes `written_at`.

Never logged: the bot token (httpx logs the request URL, which contains it, so its logger is kept
at WARNING) and raw user ids (hashed, SPEC §11).
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from receipts.check.pipeline import CheckTimedOut, DailyBudgetReached, Pipeline
from receipts.cmc.client import build_client
from receipts.config import Settings
from receipts.formatting import format_date
from receipts.models import Receipt, Verdict
from receipts.ratelimit import RateLimiter
from receipts.store import db

log = logging.getLogger("receipts.bot")

MAX_LINES = 15  # SPEC §8: the reply is at most 15 lines
MAX_CHARS = 4096  # Telegram refuses longer messages ("Message is too long")
SPAN_CHARS = 80  # a claim's span is cut to this in the reply (the receipt has it in full)
ICONS: dict[Verdict, str] = {  # web/lib.js VERDICTS[...].reply
    "correct": "✅",
    "roughly_right": "≈",
    "outdated": "⏱",
    "wrong": "❌",
    "cant_check": "❓",
}
HELP = (
    "🧾 Receipts fact-checks number-based crypto claims against CoinMarketCap data, for the date "
    "the text was written.\n\n"
    "Forward me a post or paste any text, for example:\n"
    "BTC at $97K, ETH up 5% this week and Fear & Greed at 72.\n\n"
    "In groups, send /check <text>, or reply /check to a message. Each claim gets a verdict "
    "(Correct, Roughly right, True then / outdated now, Wrong, Can't check) and a link to the full "
    "receipt. An AI model only finds the claims; every verdict is computed by plain code."
)
USAGE = "Send /check followed by the text, or reply /check to the message you want checked."
TOO_FAST = "That's {n} checks in a minute. Please wait a moment and try again."
FAILED = "Sorry, that check failed on our side. Please try again in a minute."


def user_key(user_id: int | None) -> str:
    """The rate-limit and log key: a short hash, never the raw Telegram id (SPEC §11)."""
    return hashlib.sha256(f"tg:{user_id}".encode()).hexdigest()[:12]


def _first_sentence(rule: str) -> str:
    i = rule.find(". ")
    return rule.removesuffix(".") if i == -1 else rule[:i]


def reply_text(receipt: Receipt, base_url: str) -> str:
    """The prototype's "Reply you can post" (web/lib.js replyText), at most 15 lines."""
    link = f"Full receipt: {base_url.rstrip('/')}/r/{receipt.id}"
    if receipt.withheld:
        return f"🧾 Result withheld: {receipt.withheld_reason}\n{link}"
    if not receipt.results:
        return f"🧾 {receipt.headline}\n{link}"
    checked = datetime.fromisoformat(receipt.checked_at)
    head = (
        f"🧾 Checked against CoinMarketCap data ({format_date(receipt.written_at)} post, "
        f"checked {format_date(checked.date())} {checked:%H:%M} UTC):"
    )
    lines = [
        f'{ICONS[r.verdict]} "{_short(r.claim.span)}": '
        + (_first_sentence(r.rule) if r.verdict == "cant_check" else f"CMC says {r.actual_display}")
        for r in receipt.results
    ]
    return fit(head, lines, link)


def _short(span: str) -> str:
    """The span on one line, cut to SPAN_CHARS characters with an ellipsis."""
    flat = " ".join(span.split())
    return flat if len(flat) <= SPAN_CHARS else flat[: SPAN_CHARS - 1].rstrip() + "…"


def fit(head: str, lines: list[str], link: str) -> str:
    """Head, claim lines and link within MAX_LINES lines and MAX_CHARS characters; the claims
    left out are counted on an "…and N more" line."""
    room = MAX_LINES - 2  # the head and the link
    keep = len(lines) if len(lines) <= room else room - 1
    while True:
        more = len(lines) - keep
        shown = [*lines[:keep], *([f"…and {more} more in the full receipt."] if more else [])]
        text = "\n".join([head, *shown, link])
        if len(text) <= MAX_CHARS or keep == 0:
            return text
        keep -= 1


@dataclass(frozen=True)
class Incoming:
    """What the bot needs from a Telegram message."""

    text: str
    user_id: int | None
    forwarded_on: date | None = None


class BotCore:
    """Telegram-free logic: limits, the pipeline, the reply."""

    def __init__(self, settings: Settings, pipeline: Pipeline) -> None:
        self.settings, self.pipeline = settings, pipeline
        self.limiter = RateLimiter(settings.bot_rate_limit_per_min)

    async def answer(self, msg: Incoming) -> str:
        """The reply to one message (never raises)."""
        text = msg.text.strip()
        if not text:
            return USAGE
        key = user_key(msg.user_id)
        if not self.limiter.allow(key):
            return TOO_FAST.format(n=self.settings.bot_rate_limit_per_min)
        try:
            receipt = await self.pipeline.check(text, msg.forwarded_on, "telegram")
        except DailyBudgetReached as exc:
            return str(exc)
        except CheckTimedOut as exc:  # the model or CMC was too slow; it is not a crash
            return str(exc)
        except ValueError as exc:  # empty, longer than 4000 characters
            return f"Can't check that: {exc}"
        except Exception:
            log.exception("bot check failed (user %s)", key)
            return FAILED
        log.info("bot check %s by user %s: %s", receipt.id, key, receipt.headline)
        return reply_text(receipt, self.settings.base_url)


def incoming(update: Update, text: str | None = None) -> Incoming | None:
    """The message to check: `text` (a /check argument) or the message's text or caption.

    `/check` with no text as a reply checks the replied-to message (and its forward date).
    """
    msg = update.effective_message
    if msg is None:
        return None
    user = update.effective_user.id if update.effective_user else None
    target = msg
    if text is None:
        body = msg.text or msg.caption or ""
    elif text.strip() or msg.reply_to_message is None:
        body = text
    else:
        target = msg.reply_to_message
        body = target.text or target.caption or ""
    origin = target.forward_origin
    return Incoming(body, user, origin.date.date() if origin is not None else None)


async def _send(update: Update, context: ContextTypes.DEFAULT_TYPE, msg: Incoming) -> None:
    core: BotCore = context.bot_data["core"]
    chat = update.effective_chat
    if chat is not None:
        await context.bot.send_chat_action(chat.id, ChatAction.TYPING)  # checks take seconds
    message = update.effective_message
    if message is not None:
        await message.reply_text(await core.answer(msg), disable_web_page_preview=True)


async def on_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/start and /help."""
    if update.effective_message is not None:
        await update.effective_message.reply_text(HELP)


async def on_check(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/check <text>, or /check as a reply (groups and private chats)."""
    msg = incoming(update, " ".join(context.args or []))
    if msg is not None:
        await _send(update, context, msg)


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Any text, caption or forward in a private chat."""
    msg = incoming(update)
    if msg is not None:
        await _send(update, context, msg)


def build_application(
    settings: Settings, core: BotCore
) -> Application[Any, Any, Any, Any, Any, Any]:
    """The python-telegram-bot application with the handlers registered (no network yet)."""
    if settings.telegram_bot_token is None or not settings.telegram_bot_token.get_secret_value():
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set (see .env.example).")
    app = Application.builder().token(settings.telegram_bot_token.get_secret_value()).build()
    app.bot_data["core"] = core
    app.add_handler(CommandHandler(["start", "help"], on_start))
    app.add_handler(CommandHandler("check", on_check))
    private = filters.ChatType.PRIVATE & (filters.TEXT | filters.CAPTION) & ~filters.COMMAND
    app.add_handler(MessageHandler(private, on_message))
    return app


def main(argv: list[str] | None = None) -> int:
    """`make bot` / `receipts-bot`: long polling until stopped."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines carry the token URL
    settings = Settings()
    conn: sqlite3.Connection = db.connect(settings.db_path)
    core = BotCore(settings, Pipeline(settings, build_client(settings, conn), conn=conn))
    build_application(settings, core).run_polling(allowed_updates=Update.ALL_TYPES)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
