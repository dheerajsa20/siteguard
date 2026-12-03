// SiteGuard console: app shell, router, top bar, connection banner and live alerts.
import { api } from "./api.js";
import { icon, logoMark } from "./icons.js";
import { startLive } from "./live.js";
import { emit, on, set, state, subscribe } from "./store.js";
import { $, esc, todayISO, toast, TYPE_META, timeOf } from "./ui.js";

const NAV = [
  { path: "/", name: "overview", label: "Overview", icon: "overview" },
  { path: "/incidents", name: "incidents", label: "Incidents", icon: "incidents" },
  { path: "/zones", name: "zones", label: "Zones", icon: "zone" },
  { path: "/reports", name: "reports", label: "Reports", icon: "report" },
  { path: "/settings", name: "settings", label: "Settings", icon: "settings", bottom: true },
];
const TITLES = { overview: "Overview", incidents: "Incidents", zones: "Zones", reports: "Reports", settings: "Settings" };

let current = null;          // the mounted view: { unmount, canLeave, onKey }
let renderToken = 0;

// ------------------------------------------------------------------ router
function routeFor(pathname) {
  if (pathname === "/" || pathname === "/overview") return "overview";
  const name = pathname.replace(/^\/+|\/+$/g, "");
  return TITLES[name] ? name : "notfound";
}

let shownPath = location.pathname + location.search;

/** A view can refuse to be left (unsaved changes) by returning false from canLeave(). */
function mayLeave() {
  return !(current && current.canLeave && !current.canLeave());
}

export function navigate(path, { replace = false } = {}) {
  if (path === location.pathname + location.search) return;
  if (!mayLeave()) return;
  history[replace ? "replaceState" : "pushState"]({}, "", path);
  render();
}

function onPopState() {
  if (!mayLeave()) { history.pushState({}, "", shownPath); return; }   // stay on the page
  render();
}

async function render() {
  const token = ++renderToken;
  shownPath = location.pathname + location.search;
  const name = routeFor(location.pathname);
  for (const a of document.querySelectorAll(".rail-link")) {
    const active = a.dataset.name === name;
    if (active) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  if (current && current.unmount) current.unmount();
  current = null;
  const root = $("#view");
  root.innerHTML = "";
  document.title = `${TITLES[name] || "Not found"} · SiteGuard Console`;
  try {
    const mod = await import(`./views/${name}.js`);
    if (token !== renderToken) return;                    // the user already went elsewhere
    current = (await mod.mount(root, ctx)) || {};
  } catch (e) {
    console.error(e);
    root.innerHTML = `<div class="card"><div class="empty"><strong>This screen could not be opened</strong>
      <p>${esc(e.message || "Unknown problem")}. Reload the page (F5).</p></div></div>`;
  }
}

const ctx = {
  navigate,
  openIncident: async (id, list = null) => {
    const { openIncident } = await import("./incident-drawer.js");
    openIncident(id, { list, navigate });
  },
};

// ------------------------------------------------------------------ top bar
function renderNav() {
  const items = NAV.map((n) => `${n.bottom ? '<span class="rail-spacer"></span>' : ""}
    <a class="rail-link" href="${n.path}" data-link data-name="${n.name}" title="${n.label}">
      ${icon(n.icon)}<span>${n.label}</span></a>`);
  $("#rail").innerHTML = items.join("");
}

function renderThemeButton() {
  const dark = state.theme === "dark";
  const b = $("#theme-toggle");
  b.innerHTML = icon(dark ? "sun" : "moon");
  b.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
  b.title = b.getAttribute("aria-label");
}

function renderSoundButton() {
  const b = $("#sound-toggle");
  b.innerHTML = icon(state.sound ? "volume" : "mute");
  b.setAttribute("aria-pressed", String(state.sound));
  b.setAttribute("aria-label", state.sound ? "Alert chime on (click to mute)" : "Alert chime off (click to turn on)");
  b.title = b.getAttribute("aria-label");
}

async function loadCameras() {
  const sel = $("#camera-select");
  try {
    const r = await api.get("/api/cameras");
    set({ cameras: r.cameras, defaultCamera: r.default });
  } catch { /* keep what we have; the banner explains a lost connection */ }
  sel.innerHTML = `<option value="">All cameras</option>` +
    state.cameras.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
  sel.value = state.camera;
}

function renderHealth() {
  const pill = $("#health-pill");
  const h = state.health;
  let cls = "pill", text = "Connecting…";
  if (!state.connected) { cls = "pill"; text = "Reconnecting…"; }
  else if (h && h.detector_running) { cls = "pill pill-good"; text = "Live"; }
  else if (h) { cls = "pill pill-critical"; text = "Detector stopped"; }
  pill.className = cls;
  pill.innerHTML = `<span class="dot" aria-hidden="true"></span>${text}`;
  pill.title = h && h.model ? `Model: ${h.model.description}` : "";
  if (h && h.site_name) $("#site-name").textContent = h.site_name;

  // banner only for a lost connection: the pill and the live panel already say "Detector stopped"
  const box = $("#banners");
  const html = state.connected ? "" : `<div class="banner banner-info" role="alert">${icon("wifi-off")}<p><strong>Connection lost.</strong>
      Retrying. Data on screen may be out of date.</p></div>`;
  if (box.dataset.html !== html) { box.innerHTML = html; box.dataset.html = html; }
}

// ------------------------------------------------------------------ alerts
let audio = null;
let lastChime = 0;
const CHIME_GAP_MS = 15000;      // several incidents at once ring once, not again and again
function chime(test = false) {
  if (!state.sound && !test) return;
  if (!test && Date.now() - lastChime < CHIME_GAP_MS) return;
  lastChime = Date.now();
  try {
    audio = audio || new AudioContext();
    if (audio.state === "suspended") audio.resume();
    const t = audio.currentTime + 0.02;
    [[880, 0], [660, 0.18]].forEach(([f, d]) => {
      const o = audio.createOscillator(), g = audio.createGain();
      o.type = "sine"; o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t + d);
      g.gain.exponentialRampToValueAtTime(0.22, t + d + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + d + 0.16);
      o.connect(g).connect(audio.destination);
      o.start(t + d); o.stop(t + d + 0.18);
    });
  } catch { /* no audio output: the toast still shows */ }
}

// incidents older than this (sent again after a reconnect, or while the tab was hidden)
// still appear in the feed, but without a pop-up or chime
const ALERT_MAX_AGE_MS = 60000;
function isFresh(item) {
  const t = new Date(item.ts.replace(" ", "T")).getTime();
  return !Number.isFinite(t) || Date.now() - t < ALERT_MAX_AGE_MS;
}

function onIncident(item) {
  const m = TYPE_META[item.type] || {};
  const who = `Worker #${item.track_id} · ${item.camera} · ${timeOf(item.ts)}`;
  if (!isFresh(item)) return;
  // every new incident alerts the supervisor: a pop-up with the photo and the chime
  // (missing helmet / vest in orange, danger zone / fall in red with the live view flashing)
  const critical = item.severity === "critical";
  toast({
    title: m.label || item.label, body: who, tone: critical ? "critical" : "warning", iconName: m.icon,
    image: item.snapshot ? `${item.snapshot}?w=480` : null, timeout: critical ? 9000 : 7000,
    onClick: () => ctx.openIncident(item.id),
  });
  chime();
  if (critical) emit("alarm", item);
}

// ------------------------------------------------------------------ keys
// The zone editor uses keys (Enter, Delete, arrows, Ctrl+Z) even when nothing on it has focus.
function onKeydown(e) {
  const t = e.target;
  if (e.defaultPrevented || (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)))) return;
  if (current && current.onKey && current.onKey(e)) e.preventDefault();
}

// ------------------------------------------------------------------ start
function boot() {
  $("#brand-mark").innerHTML = logoMark();
  renderNav();
  renderThemeButton();
  renderSoundButton();

  const dateInput = $("#date-input");
  dateInput.value = state.date;
  dateInput.max = todayISO();
  dateInput.addEventListener("change", () => {
    const v = dateInput.value || todayISO();
    set({ date: v > todayISO() ? todayISO() : v });
  });
  $("#camera-select").addEventListener("change", (e) => set({ camera: e.target.value }));
  $("#theme-toggle").addEventListener("click", () => set({ theme: state.theme === "dark" ? "light" : "dark" }));
  $("#sound-toggle").addEventListener("click", () => {
    set({ sound: !state.sound });
    if (state.sound) chime(true);                           // also unlocks audio in the browser
    toast({ title: state.sound ? "Alert chime on" : "Alert chime off", tone: "info", timeout: 2000 });
  });

  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-link]");
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault();
    navigate(a.getAttribute("href"));
  });
  window.addEventListener("popstate", onPopState);
  document.addEventListener("keydown", onKeydown);

  subscribe((changes) => {
    if ("theme" in changes) renderThemeButton();
    if ("sound" in changes) renderSoundButton();
    if ("health" in changes || "connected" in changes) renderHealth();
    if ("date" in changes) $("#date-input").value = state.date;
  });
  on("incident", onIncident);
  // a new camera may appear with the first incident from it
  on("incident", (item) => { if (!state.cameras.includes(item.camera)) loadCameras(); });
  // at midnight, "today" moves on: follow it if the user was looking at today
  let lastToday = todayISO();
  setInterval(() => {
    const t = todayISO();
    if (t !== lastToday) {
      if (state.date === lastToday) set({ date: t });
      $("#date-input").max = t;
      lastToday = t;
    }
  }, 30000);

  loadCameras();
  renderHealth();
  startLive();
  render();
}

boot();
