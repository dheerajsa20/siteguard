// Overview: today's numbers, live camera, incident feed and violations per hour.
import { api } from "../api.js";
import { hoursTable, legend, stackedHours } from "../charts.js";
import { icon } from "../icons.js";
import { isToday, on, set, state, subscribe } from "../store.js";
import {
  $, debounce, delta, emptyState, errorState, esc, longDate, num, relTime, skeletonLines, statusChip, TYPE_META,
} from "../ui.js";

const KPIS = [
  { key: "total", label: "Violations" },
  { key: "no_helmet", label: "Missing helmet" },
  { key: "no_vest", label: "Missing vest" },
  { key: "zone", label: "Zone entries" },
  { key: "fall", label: "Falls" },
];
const BAND = { good: "Good", warn: "Needs attention", bad: "Unsafe" };

export function feedItem(item, { isNew = false } = {}) {
  const m = TYPE_META[item.type] || { label: item.label, icon: "info", severity: item.severity };
  const thumb = item.snapshot
    ? `<img class="thumb" src="${esc(item.snapshot)}?w=160" alt="" loading="lazy" width="64" height="36">`
    : `<span class="thumb thumb-missing" title="No snapshot">${icon("camera", "icon icon-sm")}</span>`;
  return `<li class="feed-item${isNew ? " new" : ""}" tabindex="0" data-id="${item.id}"
      aria-label="${esc(m.label)}, worker ${item.track_id}, ${esc(item.camera)}, ${esc(item.ts)}, ${esc(item.status)}">
    <span class="sev-icon sev-${m.severity}">${icon(m.icon)}<span class="visually-hidden">${m.severity}</span></span>
    <div style="min-width:0">
      <div class="feed-title"><span class="truncate">${esc(m.label)}</span>
        ${item.fake ? '<span class="chip chip-fake">Sample</span>' : ""}</div>
      <div class="feed-meta">Worker #${esc(item.track_id)} · ${esc(item.camera)} ·
        <time datetime="${esc(item.ts)}" title="${esc(item.ts)}" data-ts="${esc(item.ts)}">${relTime(item.ts)}</time></div>
    </div>
    <div class="feed-side">${thumb}${statusChip(item.status)}</div>
  </li>`;
}

export async function mount(root, ctx) {
  root.innerHTML = `
    <div class="overview">
      <div id="ov-notice"></div>
      <section class="kpis" aria-label="Key numbers"><div class="kpis-grid" id="kpis">
        ${Array.from({ length: 6 }, () => `<div class="card kpi">${skeletonLines(3, [50, 30, 70])}</div>`).join("")}
      </div></section>

      <div class="ov-main">
        <section class="card live-card" id="live-card" aria-labelledby="live-title">
          <div class="card-head">
            <div class="live-head-title"><h2 id="live-title">Live view</h2><span class="sub" id="live-cam"></span></div>
            <div class="btn-group">
              <button class="btn btn-sm" id="zones-toggle" type="button">${icon("layers", "icon icon-sm")}Zones</button>
              <button class="btn btn-sm btn-icon" id="fullscreen" type="button" aria-label="Show the live view full screen" title="Full screen">${icon("expand", "icon icon-sm")}</button>
            </div>
          </div>
          <div class="live-media" id="live-media">
            <img class="stream" id="stream" alt="Live camera view with detection boxes" hidden>
            <svg class="zones" id="zone-svg" aria-hidden="true" hidden></svg>
            <div class="live-overlay-top">
              <span class="badge-live" id="live-badge"><span class="dot"></span><span id="live-badge-text">LIVE</span></span>
              <time class="live-time" id="live-time" hidden></time>
            </div>
            <div class="live-state" id="live-state"><span class="skeleton" style="width:180px;height:12px"></span>
              <p>Connecting to the camera…</p></div>
          </div>
        </section>

        <section class="card feed-card" aria-labelledby="feed-title">
          <div class="card-head"><div><h2 id="feed-title">Incidents</h2><span class="sub" id="feed-sub"></span></div>
            <a class="btn btn-sm btn-ghost" href="/incidents" data-link>View all ${icon("chevron-right", "icon icon-sm")}</a></div>
          <ul class="feed" id="feed" aria-label="Incident feed, newest first">${`<li class="feed-item">${skeletonLines(2)}</li>`.repeat(5)}</ul>
        </section>
      </div>

      <section class="card chart-card" aria-labelledby="tl-title">
          <div class="card-head"><h2 id="tl-title">Violations per hour</h2>${legend()}</div>
          <div class="card-body"><div id="timeline"><span class="skeleton" style="height:220px"></span></div>
            <details><summary>Table view</summary><div id="timeline-table"></div></details></div>
        </section>
    </div>`;

  const offs = [];
  let summary = null, feed = [], zones = null, alive = true;

  // ---------------------------------------------------------------- data
  async function loadAll() {
    try {
      const [s, list] = await Promise.all([
        api.get("/api/summary", { date: state.date, camera: state.camera }),
        api.get("/api/incidents", { date: state.date, camera: state.camera, limit: 40 }),
      ]);
      if (!alive) return;
      summary = s;
      feed = list.items;
      renderAll();
    } catch (e) {
      if (!alive) return;
      $("#kpis", root).innerHTML = `<div class="card" style="grid-column:1/-1">${errorState(e.message)}</div>`;
      $("#feed", root).innerHTML = "";
    }
    loadZones();
  }

  const refresh = debounce(async () => {
    try {
      const [s, list] = await Promise.all([
        api.get("/api/summary", { date: state.date, camera: state.camera }),
        api.get("/api/incidents", { date: state.date, camera: state.camera, limit: 40 }),
      ]);
      if (!alive) return;
      summary = s;
      const before = feed.map((i) => i.id).join(",");
      const known = new Set(feed.map((i) => i.id));
      feed = list.items;
      renderKpis();
      if (feed.map((i) => i.id).join(",") === before && feed.length) patchStatuses();   // keeps animations
      else renderFeed(new Set(feed.filter((i) => !known.has(i.id)).map((i) => i.id)));
      renderTimeline();
      renderNotice();
    } catch { /* the connection banner explains it; keep showing the last data */ }
  }, 300);

  async function loadZones() {
    try {
      zones = await api.get(`/api/zones/${encodeURIComponent(state.camera || state.defaultCamera)}`);
    } catch { zones = null; }
    if (alive) renderZones();
  }

  // ---------------------------------------------------------------- rendering
  function renderAll() {
    renderNotice();
    renderKpis();
    renderFeed();
    renderTimeline();
  }

  function renderNotice() {
    $("#ov-notice", root).innerHTML = summary && summary.fake_data
      ? `<div class="banner banner-info">${icon("info")}<p>Incidents marked “Sample” are test data.
          Remove them with <code>python scripts/fake_data.py --clear</code>.</p></div>` : "";
  }

  function upTo() { return isToday() ? new Date().getHours() : 23; }

  function renderKpis() {
    const s = summary;
    const today = isToday();
    const tile = (label, value, foot, cls = "") => `<article class="card kpi${cls}">
        <div class="kpi-head">${esc(label)}</div><div class="kpi-value">${value}</div><div class="kpi-foot">${foot}</div></article>`;
    $("#kpis", root).innerHTML =
      tile("Safety score", `${num(s.score)}<span class="kpi-of">/100</span>`,
        `<div class="band-${s.score_band}">${BAND[s.score_band] || BAND.good}</div>${delta(s.score_delta, { moreIsBad: false, unit: "pts" })}`, " kpi-score") +
      KPIS.map((k) => {
        const value = k.key === "total" ? s.total : s.counts[k.key];
        const prev = k.key === "total" ? s.total_prev : s.counts_prev[k.key];
        return tile(k.key === "total" && today ? "Violations today" : k.label, num(value), delta(value - prev));
      }).join("");
  }

  function renderFeed(newIds = new Set()) {
    const list = $("#feed", root);
    const today = isToday();
    $("#feed-sub", root).textContent = `${today ? "Today" : longDate(state.date)} · ${num(summary ? summary.total : feed.length)}`;
    if (!feed.length) {
      list.innerHTML = `<li>${today
        ? emptyState({ iconName: "check", tone: "good", title: "No incidents today" })
        : emptyState({ iconName: "calendar", title: "No incidents on this day", text: "Choose another date at the top." })}</li>`;
      return;
    }
    list.innerHTML = feed.map((i) => feedItem(i, { isNew: newIds.has(i.id) })).join("");
  }

  function patchStatuses() {
    for (const item of feed) {
      const side = root.querySelector(`.feed-item[data-id="${item.id}"] .feed-side`);
      const chip = side && side.lastElementChild;
      if (chip && chip.textContent.trim() !== (item.status[0].toUpperCase() + item.status.slice(1))) {
        chip.outerHTML = statusChip(item.status);
      }
    }
  }

  function renderTimeline() {
    stackedHours($("#timeline", root), summary.hourly, { upTo: upTo(), caption: `Violations per hour, ${longDate(state.date)}` });
    $("#timeline-table", root).innerHTML = hoursTable(summary.hourly);
  }

  // ---------------------------------------------------------------- live view
  const img = $("#stream", root), liveState = $("#live-state", root), media = $("#live-media", root);
  let hadFrame = false, streamOn = false, frameTimer = null, frameTag = null, frameUrl = null, healthAt = 0;

  // The live picture is fetched as single JPEGs a few times a second (an unchanged frame is a tiny
  // 304 answer). An endless MJPEG stream kept a browser connection open per tab, and old streams
  // were not always closed, until the browser had none left and the page said "Connection lost".
  async function pullFrame() {
    if (document.hidden) return;                               // hidden tab: no traffic
    try {
      const res = await fetch("/api/frame", { cache: "no-store", headers: frameTag ? { "If-None-Match": frameTag } : {} });
      if (res.status !== 200) return;                          // 304 = same frame, 404 = no frame yet
      frameTag = res.headers.get("ETag");
      const url = URL.createObjectURL(await res.blob());
      const next = new Image();
      next.src = url;
      try { await next.decode(); } catch { URL.revokeObjectURL(url); return; }   // decode first: no flicker
      if (!alive || !streamOn) { URL.revokeObjectURL(url); return; }
      img.src = url;
      if (frameUrl) URL.revokeObjectURL(frameUrl);
      frameUrl = url;
      if (!hadFrame) { hadFrame = true; img.hidden = false; renderLiveState(); }
    } catch { /* server busy or gone: the connection banner explains it; try again next time */ }
  }
  async function frameLoop() {
    frameTimer = null;
    if (!alive || !streamOn) return;
    await pullFrame();
    if (!alive || !streamOn) return;
    const fps = (state.health && state.health.live_fps) || 5;
    frameTimer = setTimeout(frameLoop, Math.max(40, 1000 / fps));
  }
  function startStream() {
    if (streamOn) return;
    streamOn = true;
    frameLoop();
  }
  function stopStream() {
    streamOn = false;
    clearTimeout(frameTimer);
    frameTimer = null;
    if (frameUrl) { URL.revokeObjectURL(frameUrl); frameUrl = null; }
  }

  function renderLiveState() {
    const h = state.health;
    const running = h && h.detector_running && state.connected;
    const source = h && h.detector_running && h.source ? ` · ${h.source}` : "";
    $("#live-cam", root).textContent = (state.camera || state.defaultCamera) + source;   // e.g. "cam1 · demo2.mp4"
    const badge = $("#live-badge", root);
    badge.dataset.state = running ? "live" : "stopped";
    $("#live-badge-text", root).textContent = running ? "LIVE" : "PAUSED";
    if (running && hadFrame) { liveState.hidden = true; return; }
    liveState.hidden = false;
    if (!state.connected) {
      liveState.innerHTML = `${icon("wifi-off", "icon icon-lg")}<strong>Connection lost</strong><p>Reconnecting to the SiteGuard console server…</p>`;
    } else if (h && !h.detector_running) {
      liveState.innerHTML = `${icon("camera", "icon icon-lg")}<strong>Detector stopped</strong>
        <p>${hadFrame ? "Showing the last frame received. " : ""}Start <code>main.py</code> (or <code>run_console.bat</code>) to see live video here.</p>`;
    } else {
      liveState.innerHTML = `<span class="skeleton" style="width:180px;height:12px"></span><p>Waiting for the first frame…</p>`;
    }
  }

  function renderLiveTime() {
    const h = state.health, el = $("#live-time", root);
    if (!h || h.live_frame_age === null || h.live_frame_age === undefined) { el.hidden = true; return; }
    const t = new Date(healthAt - h.live_frame_age * 1000);
    el.hidden = false;
    el.textContent = t.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
    el.setAttribute("datetime", t.toISOString());
  }

  function onHealth() {
    healthAt = Date.now();
    renderLiveState();
    renderLiveTime();
  }

  function renderZones() {
    const svg = $("#zone-svg", root);
    const btn = $("#zones-toggle", root);
    btn.setAttribute("aria-pressed", String(state.zonesOverlay));
    btn.title = state.zonesOverlay ? "Hide danger zones" : "Show danger zones";
    // (an <svg> has no .hidden property, so the attribute is set directly)
    if (!zones || !zones.frame || !zones.zones.length || !state.zonesOverlay) { svg.setAttribute("hidden", ""); return; }
    const { width, height } = zones.frame;
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
    svg.innerHTML = zones.zones.map((z) => {
      const pts = z.points.map((p) => p.join(",")).join(" ");
      const [x, y] = z.points.reduce((a, p) => [Math.min(a[0], p[0]), Math.min(a[1], p[1])], [Infinity, Infinity]);
      const fs = Math.round(width / 64);                     // label size follows the video size
      return `<polygon points="${pts}"/><text x="${x + fs / 2}" y="${y + fs * 1.4}" style="font-size:${fs}px">${esc(z.name)}</text>`;
    }).join("");
    svg.removeAttribute("hidden");
  }

  $("#zones-toggle", root).addEventListener("click", () => { set({ zonesOverlay: !state.zonesOverlay }); renderZones(); });
  $("#fullscreen", root).addEventListener("click", () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else media.requestFullscreen?.().catch(() => {});
  });
  // the feed card is as tall as the live panel on wide screens
  const ro = new ResizeObserver(() => root.style.setProperty("--live-h", `${media.clientHeight}px`));
  ro.observe(media);

  // ---------------------------------------------------------------- events
  $("#feed", root).addEventListener("click", (e) => {
    const li = e.target.closest(".feed-item[data-id]");
    if (li) ctx.openIncident(Number(li.dataset.id), feed.map((i) => i.id));
  });
  $("#feed", root).addEventListener("keydown", (e) => {
    const li = e.target.closest(".feed-item[data-id]");
    if (li && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); ctx.openIncident(Number(li.dataset.id), feed.map((i) => i.id)); }
  });
  root.addEventListener("click", (e) => { if (e.target.closest("[data-retry]")) loadAll(); });

  offs.push(on("incident", (item) => {
    if (item.ts.slice(0, 10) !== state.date) return;
    if (state.camera && item.camera !== state.camera) return;
    if (!feed.some((i) => i.id === item.id)) {
      feed = [item, ...feed].slice(0, 40);
      renderFeed(new Set([item.id]));
    }
    refresh();
  }));
  offs.push(on("summary", () => refresh()));
  offs.push(on("alarm", () => {
    const card = $("#live-card", root);
    card.classList.remove("alarm");
    void card.offsetWidth;
    card.classList.add("alarm");
    setTimeout(() => card.classList.remove("alarm"), 3200);
  }));
  offs.push(subscribe((changes) => {
    if ("date" in changes || "camera" in changes) { loadAll(); renderLiveState(); }
    if ("health" in changes || "connected" in changes) onHealth();
    if ("defaultCamera" in changes) loadZones();
  }));
  const ticker = setInterval(() => {
    for (const t of root.querySelectorAll("time[data-ts]")) t.textContent = relTime(t.dataset.ts);
    renderLiveTime();
  }, 10000);

  startStream();
  onHealth();
  await loadAll();

  return {
    unmount() {
      alive = false;
      stopStream();
      ro.disconnect();
      clearInterval(ticker);
      offs.forEach((off) => off());
    },
  };
}
