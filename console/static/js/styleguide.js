// Renders every component twice: once in the dark panel, once in the light panel.
import { icon, ICON_NAMES, logoMark } from "./icons.js";
import { ring, sparkline, legend, stackedHours, kpiTile } from "./charts.js";
import { typeChip, statusChip, delta, skeletonLines, emptyState, toast, createDrawer, TYPES } from "./ui.js";

const TOKENS = ["--bg", "--surface-1", "--surface-2", "--surface-3", "--border", "--border-strong", "--text", "--text-muted",
  "--text-faint", "--accent", "--accent-text", "--critical", "--critical-bg", "--warning", "--warning-bg", "--good",
  "--good-bg", "--info", "--series-warning", "--series-critical"];
const EXAMPLE_SERIES = {   // style-guide example values only
  no_helmet: [0, 0, 0, 0, 0, 0, 0, 2, 4, 3, 2, 1, 1, 2, 3, 2, 1, 0, 0, 0, 0, 0, 0, 0],
  no_vest:   [0, 0, 0, 0, 0, 0, 0, 1, 2, 2, 1, 1, 0, 1, 2, 1, 1, 0, 0, 0, 0, 0, 0, 0],
  zone:      [0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  fall:      [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0],
};

function panel(theme) {
  return `
  <section><h2>Colour tokens (${theme})</h2>
    <div class="sg-swatches">${TOKENS.map((t) => `<div class="sg-swatch"><div style="background:var(${t})"></div><span>${t}</span></div>`).join("")}</div>
  </section>

  <section><h2>Type scale</h2>
    <div style="font-size:var(--fs-40);font-weight:680;letter-spacing:-0.02em">40 · 92 Safety score</div>
    <div style="font-size:var(--fs-28);font-weight:600">28 · Page title 1,284</div>
    <div style="font-size:var(--fs-20);font-weight:600">20 · Section heading</div>
    <div style="font-size:var(--fs-16)">16 · Body large, drawer text 08:41:07</div>
    <div style="font-size:var(--fs-14)">14 · Default body and table text 0123456789</div>
    <div style="font-size:var(--fs-12)">12 · Captions and help text</div>
    <div class="label">Tiny label</div>
  </section>

  <section><h2>Icons</h2>
    <div class="sg-icons">${ICON_NAMES.map((n) => `<figure>${icon(n)}<figcaption>${n}</figcaption></figure>`).join("")}</div>
  </section>

  <section><h2>Buttons</h2>
    <div class="sg-row">
      <button class="btn btn-primary">${icon("check")}Acknowledge</button>
      <button class="btn">${icon("download")}Download CSV</button>
      <button class="btn btn-ghost">Cancel</button>
      <button class="btn btn-danger">${icon("trash")}Delete zone</button>
      <button class="btn btn-good">${icon("check")}Resolve</button>
      <button class="btn" disabled>Disabled</button>
    </div>
    <div class="sg-row">
      <button class="btn btn-sm">Small</button>
      <button class="btn btn-icon" aria-label="Theme">${icon("moon")}</button>
      <button class="btn btn-icon" aria-pressed="true" aria-label="Sound on">${icon("volume")}</button>
      <button class="btn btn-icon btn-sm" aria-label="Close">${icon("close", "icon icon-sm")}</button>
    </div>
  </section>

  <section><h2>Chips, pills and badges</h2>
    <div class="sg-row">${TYPES.map(typeChip).join("")}</div>
    <div class="sg-row">${statusChip("open")}${statusChip("acknowledged")}${statusChip("resolved")}
      <span class="chip chip-fake">${icon("info")}Sample data</span></div>
    <div class="sg-row">
      <span class="pill pill-good"><span class="dot"></span>Live</span>
      <span class="pill pill-critical"><span class="dot"></span>Detector stopped</span>
      <span class="pill pill-warning"><span class="dot"></span>Reconnecting…</span>
      <span class="badge-live" style="position:static"><span class="dot"></span>LIVE</span>
      <span class="kbd">g</span><span class="kbd">i</span><span class="kbd">?</span>
    </div>
  </section>

  <section><h2>Inputs</h2>
    <div class="sg-row" style="align-items:flex-start">
      <div class="field" style="width:220px"><label for="sg-a-${theme}">Worker ID</label>
        <div class="input-icon">${icon("search")}<input id="sg-a-${theme}" class="input" placeholder="Search worker #"></div>
        <span class="help">Track number shown on the video.</span></div>
      <div class="field" style="width:180px"><label for="sg-b-${theme}">Camera</label>
        <select id="sg-b-${theme}" class="select"><option>All cameras</option><option>cam1</option></select></div>
      <div class="field" style="width:170px"><label for="sg-c-${theme}">Date</label>
        <input id="sg-c-${theme}" class="input" type="date"></div>
      <div class="field" style="width:200px"><label for="sg-d-${theme}">Cooldown (seconds)</label>
        <input id="sg-d-${theme}" class="input" type="number" value="2" aria-invalid="true">
        <span class="error-text">Must be between 5 and 3600.</span></div>
    </div>
    <div class="field"><label for="sg-e-${theme}">Note</label><textarea id="sg-e-${theme}" class="input" placeholder="What was done?"></textarea></div>
    <div class="sg-row">
      <label class="switch"><input type="checkbox" checked><span class="track"></span>Telegram alerts</label>
      <label class="switch"><input type="checkbox"><span class="track"></span>Sound</label>
      <label class="checkbox"><input type="checkbox" checked>Show zones</label>
    </div>
  </section>

  <section><h2>Tabs</h2>
    <div class="tabs" role="tablist"><button class="tab" role="tab" aria-selected="true">All</button>
      <button class="tab" role="tab" aria-selected="false">Open</button><button class="tab" role="tab" aria-selected="false">Resolved</button></div>
  </section>

  <section><h2>KPI tiles</h2>
    <div class="sg-kpis">
      <div class="card kpi kpi-score">${ring(72, "warn")}<div><div class="kpi-head">Safety score</div>${delta(-6, { moreIsBad: false, unit: "pts" })}</div></div>
      ${kpiTile({ key: "h", label: "Missing helmet", iconSvg: icon("helmet"), value: 21, deltaHtml: delta(4),
        spark: sparkline(EXAMPLE_SERIES.no_helmet, { colour: "var(--warning-graphic)", label: "Missing helmet per hour" }) })}
      ${kpiTile({ key: "f", label: "Falls", iconSvg: icon("fall"), value: 1, deltaHtml: delta(-1),
        spark: sparkline(EXAMPLE_SERIES.fall, { colour: "var(--critical-graphic)", label: "Falls per hour" }) })}
    </div>
  </section>

  <section><h2>Card with table</h2>
    <div class="card"><div class="card-head"><h3>Recent incidents</h3><span class="sub">Example rows</span></div>
      <div class="table-wrap"><table class="table"><thead><tr><th>Time</th><th>Type</th><th>Worker</th><th>Status</th></tr></thead>
      <tbody>
        <tr><td>09:41:07</td><td>${typeChip("zone")}</td><td>#14</td><td>${statusChip("open")}</td></tr>
        <tr aria-selected="true"><td>09:12:44</td><td>${typeChip("no_helmet")}</td><td>#7</td><td>${statusChip("acknowledged")}</td></tr>
        <tr><td>08:03:19</td><td>${typeChip("fall")}</td><td>#3</td><td>${statusChip("resolved")}</td></tr>
      </tbody></table></div></div>
  </section>

  <section><h2>Chart</h2>
    <div class="card"><div class="card-head"><h3>Violations per hour</h3>${legend()}</div>
      <div class="card-body"><div class="sg-chart" data-theme-chart="${theme}"></div></div></div>
  </section>

  <section><h2>Loading, empty and error states</h2>
    <div class="card card-body">${skeletonLines(3)}<span class="skeleton" style="height:120px;margin-top:8px"></span></div>
    <div class="card">${emptyState({ iconName: "check", tone: "good", title: "No incidents today", text: "All workers compliant." })}</div>
  </section>

  <section><h2>Banners</h2>
    <div class="banner banner-critical">${icon("wifi-off")}<p><strong>Detector stopped.</strong> No new frame for 42 s. Check that main.py is running.</p></div>
    <div class="banner banner-warning">${icon("alert")}<p><strong>Reconnecting…</strong> Live updates paused.</p></div>
    <div class="banner banner-info">${icon("info")}<p><strong>Sample data.</strong> Generated by scripts/fake_data.py.</p></div>
  </section>

  <section><h2>Toast and drawer</h2>
    <div class="toast toast-critical" style="animation:none"><span class="toast-icon">${icon("zone")}</span>
      <div><strong>Danger zone entry</strong><p>Worker #14 · cam1 · just now</p></div>
      <button class="btn btn-ghost btn-icon btn-sm" aria-label="Dismiss">${icon("close", "icon icon-sm")}</button></div>
    <div class="sg-row"><button class="btn" data-demo-toast>Show a toast</button><button class="btn" data-demo-drawer>Open a drawer</button></div>
  </section>`;
}

document.getElementById("sg-logo").innerHTML = logoMark();
for (const theme of ["dark", "light"]) {
  const root = document.getElementById(`sg-${theme}`);
  root.innerHTML = panel(theme);
  stackedHours(root.querySelector(".sg-chart"), EXAMPLE_SERIES, { height: 200 });
}
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-demo-toast]")) {
    toast({ title: "Danger zone entry", body: "Worker #14 · cam1 · just now (example)", tone: "critical", iconName: "zone" });
  }
  if (e.target.closest("[data-demo-drawer]")) {
    const d = createDrawer({ title: "Incident #128 (example)" });
    d.body.innerHTML = `<p>Drawer content. Press Esc or the close button.</p>`;
    d.foot.innerHTML = `<button class="btn btn-primary">${icon("check")}Acknowledge</button>`;
    d.open();
  }
});
