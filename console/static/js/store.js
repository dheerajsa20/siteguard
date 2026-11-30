// Shared state for the whole console, with a tiny publish/subscribe.
import { todayISO } from "./ui.js";

function saved(key, fallback) {
  try { const v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); } catch { return fallback; }
}
function save(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode: not remembered */ }
}

const listeners = new Set();
export const state = {
  date: todayISO(),
  camera: "",                       // "" = all cameras
  cameras: [],
  defaultCamera: "cam1",
  theme: document.documentElement.dataset.theme || "dark",    // set before first paint (index.html)
  sound: saved("sg-sound", false),
  zonesOverlay: saved("sg-zones-overlay", true),
  health: null,                     // last /api/health answer
  connected: true,                  // live events connection to the server
  lastIncidentId: null,
};

export function isToday() { return state.date === todayISO(); }

export function set(changes) {
  Object.assign(state, changes);
  if ("theme" in changes) {
    document.documentElement.dataset.theme = state.theme;
    try { localStorage.setItem("sg-theme", state.theme); } catch { /* private mode: not remembered */ }
  }
  if ("sound" in changes) save("sg-sound", state.sound);
  if ("zonesOverlay" in changes) save("sg-zones-overlay", state.zonesOverlay);
  for (const fn of listeners) fn(changes);
}

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

// app-wide events (new incident, summary changed, health) for the current view
const bus = new EventTarget();
export function emit(type, detail) { bus.dispatchEvent(new CustomEvent(type, { detail })); }
export function on(type, fn) {
  const h = (e) => fn(e.detail);
  bus.addEventListener(type, h);
  return () => bus.removeEventListener(type, h);
}
