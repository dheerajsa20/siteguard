// Live updates from the server (Server-Sent Events): new incidents, summary changes, health.
//
// A browser allows only 6 open connections to one server (localhost:8000), for ALL tabs together.
// Every open console tab keeps one connection here, so a tab that is hidden (another tab in front,
// window minimised) closes it and opens it again when it is shown. Without that, a few forgotten
// console tabs used up every connection and the page kept showing "Connection lost".
import { emit, set, state } from "./store.js";
import { api } from "./api.js";

const LOST_AFTER_MS = 8000;     // a short blip (server busy, EventSource reconnecting) is not "lost"

let source = null;
let healthTimer = null;
let lostTimer = null;
let reopenTimer = null;
let healthFailures = 0;
let started = false;

function connectedNow() {
  clearTimeout(lostTimer);
  lostTimer = null;
  if (!state.connected) set({ connected: true });
}

function maybeLost() {
  if (lostTimer) return;
  lostTimer = setTimeout(() => {
    lostTimer = null;
    if (!source || source.readyState !== EventSource.OPEN) set({ connected: false });
  }, LOST_AFTER_MS);
}

async function refreshHealth() {
  if (document.hidden) return;
  try {
    const h = await api.get("/api/health", null, { timeout: 8000 });
    healthFailures = 0;
    set({ health: h });
    connectedNow();
  } catch {
    healthFailures += 1;
    if (healthFailures >= 2) set({ connected: false });     // two misses in a row (10 s): really gone
  }
}

function openEvents() {
  closeEvents();
  const url = state.lastIncidentId !== null ? `/api/events?since=${state.lastIncidentId}` : "/api/events";
  const es = new EventSource(url);
  source = es;
  es.addEventListener("open", connectedNow);
  es.addEventListener("error", () => {
    if (source !== es) return;
    maybeLost();
    // CLOSED means the browser gave up retrying by itself: open a new one a bit later
    if (es.readyState === EventSource.CLOSED && !reopenTimer) {
      reopenTimer = setTimeout(() => { reopenTimer = null; if (!document.hidden) openEvents(); }, 3000);
    }
  });
  es.addEventListener("hello", (e) => {
    const d = JSON.parse(e.data);
    if (state.lastIncidentId === null) state.lastIncidentId = d.last_id;
    connectedNow();
  });
  es.addEventListener("incident", (e) => {
    const item = JSON.parse(e.data);
    state.lastIncidentId = Math.max(state.lastIncidentId || 0, item.id);
    emit("incident", item);
  });
  es.addEventListener("summary", (e) => emit("summary", JSON.parse(e.data)));
  es.addEventListener("health", (e) => { set({ health: JSON.parse(e.data) }); connectedNow(); });
  es.addEventListener("problem", (e) => emit("problem", JSON.parse(e.data)));
}

function closeEvents() {
  clearTimeout(reopenTimer);
  reopenTimer = null;
  clearTimeout(lostTimer);
  lostTimer = null;
  if (source) source.close();
  source = null;
}

export function startLive() {
  refreshHealth();
  clearInterval(healthTimer);
  healthTimer = setInterval(refreshHealth, 5000);       // also detects a stopped server
  if (!document.hidden) openEvents();
  if (started) return;
  started = true;
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      closeEvents();                                     // give the connection back while hidden
    } else {
      healthFailures = 0;
      openEvents();                                      // catches up on incidents missed meanwhile
      refreshHealth();
    }
  });
}
