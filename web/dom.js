// DOM helpers shared by the views. h() never parses HTML: strings become text nodes.
import { VERDICTS } from "./lib.js";

export const $ = (sel) => document.querySelector(sel);

/** Build an element. Strings and numbers become text nodes; props set attributes/handlers. */
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

/** A verdict pill in the prototype's style. */
export function pill(verdict) {
  const v = VERDICTS[verdict];
  return h("span", { class: `v ${v.cls}` }, h("i", { "aria-hidden": "true" }, v.icon), v.label);
}

/** GET/POST JSON; throws an Error (with `.status`) and a readable message on a non-2xx answer. */
export async function api(path, options) {
  const resp = await fetch(path, options);
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    // the server's own words when it gives them (rate limit, daily credit budget, bad input)
    const fallback = resp.status === 429 ? "Too many checks; try again in a minute." : "The request was rejected.";
    const err = new Error(typeof body.detail === "string" ? body.detail : fallback);
    err.status = resp.status;
    throw err;
  }
  return body;
}

/** Copy text; report the outcome in `msg` (a status element). */
export async function copyTo(text, msg) {
  try {
    await navigator.clipboard.writeText(text);
    msg.textContent = "Copied.";
  } catch {
    msg.textContent = "Copy was blocked here; select the text instead.";
  }
}
