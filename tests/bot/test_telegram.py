"""T2.8: the Telegram bot with fake updates (real python-telegram-bot objects, no network)."""

import logging
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from telegram import Chat, Message, MessageOriginUser, Update, User
from telegram.ext import Application

from receipts.bot import telegram as t
from receipts.check.pipeline import CheckTimedOut, DailyBudgetReached, Pipeline
from receipts.cmc.client import build_client
from receipts.config import Settings
from receipts.store import db

WHEN = datetime(2026, 11, 22, 9, 30, tzinfo=UTC)
ALICE = User(id=4242, first_name="Alice", is_bot=False)
BASE = "https://receipts.test"
FAKE_TOKEN = "123:fake"  # noqa: S105 (never valid; no network in tests)


def settings(tmp_path: Path, **kw: Any) -> Settings:
    base: dict[str, Any] = {
        "mock_mode": True,
        "cmc_fixture_set": "demo",
        "db_path": tmp_path / "r.db",
        "llm_recorded_dir": tmp_path / "rec",
        "base_url": BASE,
    }
    return Settings(**(base | kw))


def core(tmp_path: Path, **kw: Any) -> t.BotCore:
    cfg = settings(tmp_path, **kw)
    conn = db.connect(cfg.db_path)
    return t.BotCore(cfg, Pipeline(cfg, build_client(cfg, conn), conn=conn))


# ------------------------------------------------------------------ reply text


async def test_reply_text_is_the_prototype_reply(tmp_path: Path) -> None:
    receipt = await core(tmp_path).pipeline.check("BTC at 97K and ETH at 3.4K.")
    lines = t.reply_text(receipt, BASE + "/").splitlines()
    assert lines[0].startswith("🧾 Checked against CoinMarketCap data (22 Nov 2026 post, checked ")
    assert lines[0].endswith(" UTC):")
    assert lines[1].startswith('✅ "BTC at 97K": CMC says $')
    assert lines[2].startswith('✅ "ETH at 3.4K": CMC says $')
    assert lines[3] == f"Full receipt: {BASE}/r/{receipt.id}"


async def test_reply_text_cant_check_uses_the_rules_first_sentence(tmp_path: Path) -> None:
    receipt = await core(tmp_path).pipeline.check("BTC will hit $150K by March.")
    (line,) = [x for x in t.reply_text(receipt, BASE).splitlines() if x.startswith("❓")]
    assert line.startswith('❓ "') and not line.endswith(".")  # noqa: PT018


async def test_reply_text_never_exceeds_15_lines(tmp_path: Path) -> None:
    receipt = await core(tmp_path).pipeline.check("BTC at 97K and ETH at 3.4K.")
    many = receipt.model_copy(update={"results": receipt.results * 10})  # 20 claims
    lines = t.reply_text(many, BASE).splitlines()
    assert len(lines) == t.MAX_LINES
    assert lines[-2] == "…and 8 more in the full receipt."
    assert lines[-1].startswith("Full receipt: ")


async def test_reply_text_fits_one_telegram_message(tmp_path: Path) -> None:
    # #6: long spans (input can be 4000 characters) must not push the reply past 4096
    receipt = await core(tmp_path).pipeline.check("BTC at 97K and ETH at 3.4K.")
    long_span = "BTC at 97K " + "and so on\nand on " * 200
    claim = receipt.results[0].claim.model_copy(update={"span": long_span})
    result = receipt.results[0].model_copy(update={"claim": claim})
    huge = receipt.model_copy(update={"results": [result] * 13})
    reply = t.reply_text(huge, BASE)
    assert len(reply) <= t.MAX_CHARS
    lines = reply.splitlines()
    assert len(lines) == 15  # a newline inside a span doesn't add lines
    assert lines[1].startswith('✅ "BTC at 97K and so on and on')
    assert '…": CMC says $' in lines[1]
    assert len(lines[1].split('"')[1]) <= t.SPAN_CHARS


def test_fit_drops_claim_lines_until_the_reply_fits() -> None:
    lines = ["x" * 2100] * 4
    out = t.fit("head", lines, "link")
    assert len(out) <= t.MAX_CHARS
    assert out.splitlines() == ["head", "x" * 2100, "…and 3 more in the full receipt.", "link"]
    only_more = t.fit("head", ["x" * 5000], "link")  # not even one line fits
    assert only_more.splitlines() == ["head", "…and 1 more in the full receipt.", "link"]
    assert t.fit("head", ["a"], "link") == "head\na\nlink"


async def test_reply_text_withheld_and_no_claims(tmp_path: Path) -> None:
    receipt = await core(tmp_path).pipeline.check("The group has 10,000 members.")
    assert t.reply_text(receipt, BASE).splitlines()[0] == f"🧾 {receipt.headline}"
    withheld = receipt.model_copy(
        update={"withheld": True, "withheld_reason": "Numbers, no claims."}
    )
    assert t.reply_text(withheld, BASE).splitlines()[0] == "🧾 Result withheld: Numbers, no claims."


# ------------------------------------------------------------------ BotCore


async def test_answer_checks_and_links_the_receipt(tmp_path: Path) -> None:
    reply = await core(tmp_path).answer(t.Incoming("BTC at 97K and ETH at 3.4K.", 1))
    assert "✅" in reply
    assert f"Full receipt: {BASE}/r/r_" in reply


async def test_answer_uses_the_forward_date(tmp_path: Path) -> None:
    msg = t.Incoming("ETH just hit $3,250.", 1, forwarded_on=date(2026, 11, 1))
    reply = await core(tmp_path).answer(msg)
    assert "(1 Nov 2026 post," in reply
    assert "⏱" in reply  # true then, outdated now


async def test_answer_limits(tmp_path: Path) -> None:
    bot = core(tmp_path, bot_rate_limit_per_min=2)
    assert await bot.answer(t.Incoming("   ", 1)) == t.USAGE
    too_long = await bot.answer(t.Incoming("x" * 4001, 1))
    assert too_long.startswith("Can't check that: ")
    assert "4000" in too_long
    assert "✅" in await bot.answer(t.Incoming("BTC at 97K", 1))  # 2nd counted attempt
    assert await bot.answer(t.Incoming("BTC at 97K", 1)) == t.TOO_FAST.format(n=2)
    assert "✅" in await bot.answer(t.Incoming("BTC at 97K", 2))  # per user


async def test_answer_daily_budget_and_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    bot = core(tmp_path)

    async def over(*a: Any, **k: Any) -> Any:
        raise DailyBudgetReached(450)

    monkeypatch.setattr(bot.pipeline, "check", over)
    assert "Checks resume at 00:00 UTC" in await bot.answer(t.Incoming("BTC at 97K", 1))

    async def slow(*a: Any, **k: Any) -> Any:
        raise CheckTimedOut(50)

    monkeypatch.setattr(bot.pipeline, "check", slow)
    assert "took longer than 50 seconds" in await bot.answer(t.Incoming("BTC at 97K", 1))

    async def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("db gone")

    monkeypatch.setattr(bot.pipeline, "check", boom)
    with caplog.at_level(logging.ERROR, logger="receipts.bot"):
        assert await bot.answer(t.Incoming("BTC at 97K", 4242)) == t.FAILED
    assert t.user_key(4242) in caplog.text
    assert "4242" not in caplog.text.replace(t.user_key(4242), "")  # the raw id is never logged


def test_user_key_is_a_stable_hash() -> None:
    assert t.user_key(4242) == t.user_key(4242) != t.user_key(4243)
    assert len(t.user_key(None)) == 12


# ------------------------------------------------------------------ handlers, fake updates

PRIVATE = Chat(id=4242, type=Chat.PRIVATE)
GROUP = Chat(id=-100, type=Chat.SUPERGROUP, title="Crypto chat")


def update(text: str | None, chat: Chat = PRIVATE, **kw: Any) -> Update:
    msg = Message(message_id=1, date=WHEN, chat=chat, from_user=ALICE, text=text, **kw)
    return Update(update_id=1, message=msg)


class Sent:
    """Captures reply_text / send_chat_action instead of calling Telegram."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.replies: list[str] = []
        self.actions: list[Any] = []

        async def reply(msg: Message, text: str, **kw: Any) -> None:
            self.replies.append(text)

        monkeypatch.setattr(Message, "reply_text", reply)

    def context(self, bot_core: t.BotCore, args: list[str] | None = None) -> Any:
        async def action(chat_id: int, action: Any) -> None:
            self.actions.append(action)

        return SimpleNamespace(
            bot_data={"core": bot_core}, args=args, bot=SimpleNamespace(send_chat_action=action)
        )


def app(tmp_path: Path) -> Application[Any, Any, Any, Any, Any, Any]:
    return t.build_application(settings(tmp_path, telegram_bot_token=FAKE_TOKEN), core(tmp_path))


def handled_by(application: Application[Any, Any, Any, Any, Any, Any], upd: Update) -> list[Any]:
    return [h.callback for h in application.handlers[0] if h.check_update(upd)]


async def test_private_text_is_checked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent = Sent(monkeypatch)
    upd = update("BTC at 97K and ETH at 3.4K.")
    assert handled_by(app(tmp_path), upd) == [t.on_message]
    await t.on_message(upd, sent.context(core(tmp_path)))
    assert sent.actions == ["typing"]
    (reply,) = sent.replies
    assert reply.startswith("🧾 Checked against CoinMarketCap data")


async def test_forwarded_message_uses_its_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = Sent(monkeypatch)
    origin = MessageOriginUser(date=datetime(2026, 11, 1, 18, 0, tzinfo=UTC), sender_user=ALICE)
    upd = update("ETH just hit $3,250.", forward_origin=origin)
    await t.on_message(upd, sent.context(core(tmp_path)))
    assert "(1 Nov 2026 post," in sent.replies[0]


async def test_forwarded_caption_is_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = Sent(monkeypatch)
    upd = update(None, caption="BTC at 97K")
    assert handled_by(app(tmp_path), upd) == [t.on_message]
    await t.on_message(upd, sent.context(core(tmp_path)))
    assert "✅" in sent.replies[0]


async def test_group_check_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from telegram import MessageEntity

    sent = Sent(monkeypatch)
    application = app(tmp_path)
    assert handled_by(application, update("BTC at 97K", GROUP)) == []  # plain group text: ignored
    for text in ("/check BTC at 97K", "/check@ReceiptsBot BTC at 97K"):
        length = len(text.split()[0])
        entity = MessageEntity(type=MessageEntity.BOT_COMMAND, offset=0, length=length)
        cmd = update(text, GROUP, entities=[entity])
        cmd.message.set_bot(SimpleNamespace(username="ReceiptsBot"))  # type: ignore[union-attr,arg-type]
        assert handled_by(application, cmd) == [t.on_check]
    await t.on_check(cmd, sent.context(core(tmp_path), ["BTC", "at", "97K"]))
    assert "✅" in sent.replies[0]


async def test_check_as_a_reply_checks_the_replied_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = Sent(monkeypatch)
    origin = MessageOriginUser(date=datetime(2026, 11, 1, tzinfo=UTC), sender_user=ALICE)
    target = Message(
        2, WHEN, GROUP, from_user=ALICE, text="ETH just hit $3,250.", forward_origin=origin
    )
    upd = update("/check", GROUP, reply_to_message=target)
    await t.on_check(upd, sent.context(core(tmp_path), []))
    assert "(1 Nov 2026 post," in sent.replies[0]
    await t.on_check(update("/check", GROUP), sent.context(core(tmp_path), []))
    assert sent.replies[1] == t.USAGE


async def test_too_long_and_rate_limited_updates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = Sent(monkeypatch)
    bot = core(tmp_path, bot_rate_limit_per_min=1)
    await t.on_message(update("x" * 4001), sent.context(bot))
    await t.on_message(update("BTC at 97K"), sent.context(bot))
    assert sent.replies[0].startswith("Can't check that:")
    assert sent.replies[1] == t.TOO_FAST.format(n=1)


async def test_start_help_and_empty_updates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = Sent(monkeypatch)
    await t.on_start(update("/start"), sent.context(core(tmp_path)))
    assert sent.replies == [t.HELP]
    empty = Update(update_id=2)  # e.g. a poll answer: nothing to reply to
    await t.on_start(empty, sent.context(core(tmp_path)))
    await t.on_message(empty, sent.context(core(tmp_path)))
    await t.on_check(empty, sent.context(core(tmp_path), None))
    assert sent.replies == [t.HELP]
    assert t.incoming(empty) is None


# ------------------------------------------------------------------ wiring


def test_build_application_needs_a_token(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="TELEGRAM_BOT_TOKEN is not set"):
        t.build_application(settings(tmp_path), core(tmp_path))
    assert len(app(tmp_path).handlers[0]) == 3


def test_main_polls_and_hides_the_token_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    polled: list[Any] = []
    monkeypatch.setattr(t, "Settings", lambda: settings(tmp_path, telegram_bot_token=FAKE_TOKEN))
    monkeypatch.setattr(Application, "run_polling", lambda self, **kw: polled.append(kw))
    assert t.main([]) == 0
    assert polled == [{"allowed_updates": Update.ALL_TYPES}]
    assert logging.getLogger("httpx").level == logging.WARNING
