// Small UI helpers shared by every screen. No framework: template strings + DOM.
import { icon } from "./icons.js";

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

/** Escape text before putting it into HTML. Use for every value that comes from data. */
export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

export const TYPES = ["no_helmet", "no_vest", "zone", "fall"];
export const TYPE_META = {
  no_helmet: { label: "Missing helmet", short: "No helmet", icon: "helmet", severity: "warning", hatch: false },
  no_vest:   { label: "Missing vest",   short: "No vest",   icon: "vest",   severity: "warning", hatch: true },
  zone:      { label: "Danger zone",    short: "Zone entry", icon: "zone",  severity: "critical", hatch: false },
  fall:      { label: "Fall",           short: "Fall",      icon: "fall",   severity: "critical", hatch: true },
};
export const STATUS_META = {
  open:         { label: "Open",         cls: "chip",       icon: null },
  acknowledged: { label: "Acknowledged", cls: "chip chip-info", icon: "clock" },
  resolved:     { label: "Resolved",     cls: "chip chip-good", icon: "check" },
};

export function typeChip(type) {
  const m = TYPE_META[type] || { label: type, icon: "info", severity: "warning" };
  return `<span class="chip chip-${m.severity}">${icon(m.icon)}${esc(m.label)}</span>`;
}

export function statusChip(status) {
  const m = STATUS_META[status] || STATUS_META.open;
  const mark = m.icon ? icon(m.icon) : '<span class="dot" aria-hidden="true"></span>';
  return `<span class="${m.cls}">${mark}${m.label}</span>`;
}

export function severityText(type) {
  return (TYPE_META[type] || {}).severity === "critical" ? "Critical" : "Warning";
}

// ------------------------------------------------------------------ time and numbers
/** 'YYYY-MM-DD HH:MM:SS' (local time, as main.py saves it) -> Date */
export function parseTs(ts) {
  if (!ts) return null;
  const [d, t = "00:00:00"] = String(ts).split(" ");
  const [y, m, day] = d.split("-").map(Number);
  const [hh, mm, ss] = t.split(":").map(Number);
  const out = new Date(y, m - 1, day, hh, mm, ss || 0);
  return Number.isNaN(out.getTime()) ? null : out;
}

export function todayISO(date = new Date()) {
  const p = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())}`;
}

export function addDays(iso, n) {
  const d = parseTs(`${iso} 12:00:00`);
  d.setDate(d.getDate() + n);
  return todayISO(d);
}

export function timeOf(ts) { return ts ? String(ts).slice(11, 19) : "—"; }

export function relTime(ts, now = Date.now()) {
  const d = typeof ts === "string" ? parseTs(ts) : ts;
  if (!d) return "—";
  const s = Math.max(0, Math.round((now - d.getTime()) / 1000));
  if (s < 5) return "just now";
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 6 * 3600) return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min ago`;
  const today = todayISO(new Date(now));
  const day = todayISO(d);
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  if (day === today) return `today ${hm}`;
  if (day === addDays(today, -1)) return `yesterday ${hm}`;
  return `${d.toLocaleDateString(undefined, { day: "numeric", month: "short" })} ${hm}`;
}

export function longDate(iso) {
  const d = parseTs(`${iso} 12:00:00`);
  return d ? d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long", year: "numeric" }) : iso;
}

export const nf = new Intl.NumberFormat();
export function num(n) { return n === null || n === undefined ? "—" : nf.format(n); }

export function reducedMotion() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Make the number in `el` tick to `to`, with a short highlight when it changes. */
export function tween(el, to, { duration = 450, suffix = "" } = {}) {
  if (!el) return;
  const from = Number(el.dataset.value ?? NaN);
  el.dataset.value = to;
  if (Number.isNaN(from) || from === to || reducedMotion()) {
    el.textContent = num(to) + suffix;
    if (!Number.isNaN(from) && from !== to) flash(el);
    return;
  }
  const start = performance.now();
  const step = (t) => {
    const k = Math.min(1, (t - start) / duration);
    const eased = 1 - Math.pow(1 - k, 3);
    el.textContent = num(Math.round(from + (to - from) * eased)) + suffix;
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
  flash(el);
}

export function flash(el) {
  el.classList.remove("flash");
  void el.offsetWidth;            // restart the animation
  el.classList.add("flash");
}

/** Delta text vs yesterday. For violations more is worse; for the score more is better. */
export function delta(change, { moreIsBad = true, unit = "" } = {}) {
  if (change === null || change === undefined) return "";
  if (change === 0) return `<span class="delta delta-flat">Same as yesterday</span>`;
  const up = change > 0;
  const bad = moreIsBad ? up : !up;
  const text = `${up ? "+" : "−"}${Math.abs(change)}${unit === "pts" ? " pts" : ""} vs yesterday`;
  const said = `${Math.abs(change)} ${unit === "pts" ? "points" : ""} ${up ? "more" : "fewer"} than yesterday`;
  return `<span class="delta ${bad ? "delta-bad" : "delta-good"}" aria-label="${said}">${icon(up ? "arrow-up" : "arrow-down")}${text}</span>`;
}

// ------------------------------------------------------------------ live region, toasts
let liveRegion;
export function announce(message, assertive = false) {
  if (!liveRegion) {
    liveRegion = document.createElement("div");
    liveRegion.className = "visually-hidden";
    liveRegion.setAttribute("aria-live", "polite");
    liveRegion.setAttribute("role", "status");
    document.body.append(liveRegion);
  }
  liveRegion.setAttribute("aria-live", assertive ? "assertive" : "polite");
  liveRegion.textContent = "";
  setTimeout(() => { liveRegion.textContent = message; }, 30);
}

function toastBox() {
  let box = $(".toasts");
  if (!box) {
    box = document.createElement("div");
    box.className = "toasts";
    document.body.append(box);
  }
  return box;
}

/**
 * Show a non-blocking toast. tone: "info" | "good" | "warning" | "critical".
 * Returns a function that closes it.
 */
export function toast({ title, body = "", tone = "info", image = null, timeout = 5000, iconName = null, onClick = null }) {
  const el = document.createElement("div");
  el.className = `toast toast-${tone}`;
  const ic = iconName || { good: "check", critical: "alert", warning: "alert", info: "info" }[tone] || "info";
  el.innerHTML = `
    <span class="toast-icon">${icon(ic)}</span>
    <div><strong>${esc(title)}</strong>${body ? `<p>${esc(body)}</p>` : ""}
      ${image ? `<img src="${esc(image)}" alt="" loading="lazy">` : ""}</div>
    <button class="btn btn-ghost btn-icon btn-sm" aria-label="Dismiss notification">${icon("close", "icon icon-sm")}</button>`;
  const close = () => {
    if (!el.isConnected) return;
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 160);
  };
  el.querySelector("button").addEventListener("click", (e) => { e.stopPropagation(); close(); });
  if (onClick) {
    el.style.cursor = "pointer";
    el.addEventListener("click", () => { onClick(); close(); });
  }
  const box = toastBox();
  box.append(el);
  while (box.children.length > 4) box.firstElementChild.remove();      // never a wall of toasts
  if (timeout) setTimeout(close, timeout);
  announce(`${title}. ${body}`, tone === "critical");
  return close;
}

// ------------------------------------------------------------------ drawer
/** A side drawer with focus trap, Esc to close and focus restored to where it was. */
export function createDrawer({ title = "", labelledBy = "drawer-title", onClose = null } = {}) {
  const backdrop = document.createElement("div");
  backdrop.className = "drawer-backdrop";
  const el = document.createElement("aside");
  el.className = "drawer";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-modal", "true");
  el.setAttribute("aria-labelledby", labelledBy);
  el.innerHTML = `
    <div class="drawer-head"><h2 id="${labelledBy}">${esc(title)}</h2>
      <div class="drawer-actions btn-group"></div>
      <button class="btn btn-ghost btn-icon" data-close aria-label="Close">${icon("close")}</button></div>
    <div class="drawer-body"></div>
    <div class="drawer-foot"></div>`;
  let returnFocus = null;
  const api = {
    el,
    head: el.querySelector(".drawer-actions"),
    body: el.querySelector(".drawer-body"),
    foot: el.querySelector(".drawer-foot"),
    titleEl: el.querySelector("h2"),
    isOpen: false,
    open() {
      if (api.isOpen) return;
      returnFocus = document.activeElement;
      document.body.append(backdrop, el);
      document.body.classList.add("drawer-open");
      requestAnimationFrame(() => { backdrop.classList.add("open"); el.classList.add("open"); });
      api.isOpen = true;
      setTimeout(() => el.querySelector("[data-close]").focus(), 30);
    },
    close() {
      if (!api.isOpen) return;
      api.isOpen = false;
      backdrop.classList.remove("open");
      el.classList.remove("open");
      setTimeout(() => { backdrop.remove(); el.remove(); }, 220);
      document.body.classList.remove("drawer-open");
      // the list may have been redrawn while the drawer was open: find the same row again
      let target = returnFocus;
      if (target && !target.isConnected && target.dataset && target.dataset.id) {
        target = document.querySelector(`${target.tagName.toLowerCase()}[data-id="${CSS.escape(target.dataset.id)}"]`);
      }
      if (target && target.isConnected) target.focus();
      if (onClose) onClose();
    },
  };
  backdrop.addEventListener("click", api.close);
  el.querySelector("[data-close]").addEventListener("click", api.close);
  el.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.stopPropagation(); api.close(); }
    if (e.key === "Tab") {                                   // keep focus inside the drawer
      const items = $$('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])', el)
        .filter((x) => !x.disabled && x.offsetParent !== null);
      if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });
  return api;
}

// ------------------------------------------------------------------ states
export function skeletonLines(n = 3, widths = [100, 80, 60]) {
  return Array.from({ length: n }, (_, i) =>
    `<span class="skeleton skeleton-text" style="width:${widths[i % widths.length]}%"></span>`).join("");
}

export function emptyState({ iconName = "info", title, text = "", tone = "", action = "" }) {
  return `<div class="empty">
    <span class="empty-icon ${tone}">${icon(iconName, "icon icon-lg")}</span>
    <strong>${esc(title)}</strong>${text ? `<p>${esc(text)}</p>` : ""}${action}</div>`;
}

export function errorState(message, retryLabel = "Try again") {
  return `<div class="empty">
    <span class="empty-icon">${icon("wifi-off", "icon icon-lg")}</span>
    <strong>Could not load this</strong><p>${esc(message)}</p>
    <button class="btn" data-retry>${icon("refresh")}${esc(retryLabel)}</button></div>`;
}

export function debounce(fn, ms = 250) {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

export function snapshotUrl(url, width) {
  return url ? `${url}${width ? `?w=${width}` : ""}` : null;
}
