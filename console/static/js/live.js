// Live updates from the server (Server-Sent Events): new incidents, summary changes, health.
import { emit, set, state } from "./store.js";
import { api } from "./api.js";

let source = null;
let healthTimer = null;

async function refreshHealth() {
  try {
    const h = await api.get("/api/health", null, { timeout: 5000 });
    set({ health: h, connected: true });
  } catch {
    set({ connected: false });
  }
}

export function startLive() {
  refreshHealth();
  clearInterval(healthTimer);
  healthTimer = setInterval(refreshHealth, 5000);       // also detects a stopped server quickly

  if (source) source.close();
  const url = state.lastIncidentId !== null ? `/api/events?since=${state.lastIncidentId}` : "/api/events";
  source = new EventSource(url);
  source.addEventListener("open", () => set({ connected: true }));
  source.addEventListener("error", () => set({ connected: false }));    // EventSource retries by itself
  source.addEventListener("hello", (e) => {
    const d = JSON.parse(e.data);
    if (state.lastIncidentId === null) state.lastIncidentId = d.last_id;
    set({ connected: true });
  });
  source.addEventListener("incident", (e) => {
    const item = JSON.parse(e.data);
    state.lastIncidentId = Math.max(state.lastIncidentId || 0, item.id);
    emit("incident", item);
  });
  source.addEventListener("summary", (e) => emit("summary", JSON.parse(e.data)));
  source.addEventListener("health", (e) => set({ health: JSON.parse(e.data), connected: true }));
  source.addEventListener("problem", (e) => emit("problem", JSON.parse(e.data)));
}
