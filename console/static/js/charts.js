// Charts drawn by hand in SVG (no chart library): score ring, sparklines, hourly stacked bars.
// Colours: amber = warning (helmet, vest), red = critical (zone, fall); vest and fall are hatched,
// and every chart has a legend, a tooltip and a table view, so colour is never the only signal.
import { esc, num, TYPES, TYPE_META } from "./ui.js";

let uid = 0;
const BAND_COLOUR = { good: "var(--good-graphic)", warn: "var(--warning-graphic)", bad: "var(--critical-graphic)" };

/** Ring gauge 0-100 for the safety score. */
export function ring(score, band, { size = 104, label = "Safety score" } = {}) {
  const r = 44, c = 2 * Math.PI * r;
  const value = Math.max(0, Math.min(100, Number(score) || 0));
  const off = c * (1 - value / 100);
  return `<div class="ring" style="width:${size}px;height:${size}px" role="img"
      aria-label="${esc(label)}: ${value} out of 100">
    <svg viewBox="0 0 100 100" aria-hidden="true">
      <circle class="track" cx="50" cy="50" r="${r}" fill="none" stroke-width="9"/>
      <circle class="bar" cx="50" cy="50" r="${r}" fill="none" stroke-width="9" stroke-linecap="round"
        stroke="${BAND_COLOUR[band] || BAND_COLOUR.good}" stroke-dasharray="${c.toFixed(2)}" stroke-dashoffset="${off.toFixed(2)}"/>
    </svg>
    <div class="ring-value"><strong data-ring-value>${value}</strong><span>of 100</span></div>
  </div>`;
}

/** Update an existing ring in place (so it animates). */
export function updateRing(el, score, band) {
  const bar = el.querySelector(".bar");
  if (!bar) return;
  const c = 2 * Math.PI * 44;
  bar.style.strokeDashoffset = (c * (1 - Math.max(0, Math.min(100, score)) / 100)).toFixed(2);
  bar.setAttribute("stroke", BAND_COLOUR[band] || BAND_COLOUR.good);
  el.setAttribute("aria-label", `Safety score: ${score} out of 100`);
}

/** Small 24-hour sparkline. values: 24 numbers; upTo: last hour to draw (today = current hour). */
export function sparkline(values, { colour = "var(--text-muted)", upTo = 23, label = "", min = null, max = null } = {}) {
  const w = 96, h = 28, pad = 2;
  const pts = values.slice(0, upTo + 1);
  if (!pts.length) return "";
  const lo = min ?? Math.min(0, ...pts);
  const hi = max ?? Math.max(1, ...pts);
  const x = (i) => pad + (i / 23) * (w - 2 * pad);
  const y = (v) => h - pad - ((v - lo) / (hi - lo || 1)) * (h - 2 * pad);
  const line = pts.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(" ");
  const area = `${line} L${x(pts.length - 1).toFixed(1)} ${h - pad} L${x(0).toFixed(1)} ${h - pad} Z`;
  const last = pts[pts.length - 1];
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(label)}">
    <path class="area" d="${area}" fill="${colour}"/>
    <path class="line" d="${line}" stroke="${colour}"/>
    <circle cx="${x(pts.length - 1).toFixed(1)}" cy="${y(last).toFixed(1)}" r="2.5" fill="${colour}"/>
  </svg>`;
}

function seriesFill(type, id) {
  const m = TYPE_META[type];
  const colour = m.severity === "critical" ? "var(--series-critical)" : "var(--series-warning)";
  return m.hatch ? `url(#hatch-${m.severity}-${id})` : colour;
}

function patternDefs(id) {
  const one = (sev, colour) => `
    <pattern id="hatch-${sev}-${id}" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="6" height="6" fill="${colour}" opacity="0.35"/>
      <line x1="0" y1="0" x2="0" y2="6" stroke="${colour}" stroke-width="3.2"/>
    </pattern>`;
  return `<defs>${one("warning", "var(--series-warning)")}${one("critical", "var(--series-critical)")}</defs>`;
}

/** Legend with a swatch per type (hatched swatches for vest and fall). */
export function legend(types = TYPES) {
  const id = ++uid;
  return `<div class="legend" role="list">${types.map((t) => `
    <span class="legend-item" role="listitem">
      <svg class="legend-swatch" viewBox="0 0 12 12" aria-hidden="true">${patternDefs(id)}
        <rect width="12" height="12" rx="3" fill="${seriesFill(t, id)}"/></svg>${esc(TYPE_META[t].label)}</span>`).join("")}
  </div>`;
}

/**
 * Hourly stacked bar chart. series: {type: [24 counts]}. Draws into `host` (a positioned element),
 * redraws on resize, shows a tooltip on hover/focus, and includes a table view for screen readers.
 * upTo: hours after this are "not yet" (drawn faint) when the date is today.
 */
export function stackedHours(host, series, { height = 220, upTo = 23, caption = "Violations per hour" } = {}) {
  const id = ++uid;
  const totals = Array.from({ length: 24 }, (_, h) => TYPES.reduce((s, t) => s + (series[t]?.[h] || 0), 0));
  const maxV = Math.max(4, ...totals);
  const step = maxV <= 5 ? 1 : maxV <= 12 ? 2 : maxV <= 25 ? 5 : maxV <= 60 ? 10 : Math.ceil(maxV / 5 / 10) * 10;
  const top = Math.ceil(maxV / step) * step;

  if (getComputedStyle(host).position === "static") host.style.position = "relative";
  function draw() {
    const width = Math.max(280, host.clientWidth || 600);
    const m = { l: 32, r: 8, t: 8, b: 24 };
    const iw = width - m.l - m.r, ih = height - m.t - m.b;
    const bw = iw / 24, gap = Math.min(6, bw * 0.28);
    const y = (v) => m.t + ih - (v / top) * ih;
    let grid = "";
    for (let v = 0; v <= top; v += step) {
      grid += `<line x1="${m.l}" x2="${width - m.r}" y1="${y(v)}" y2="${y(v)}"/>
        <text x="${m.l - 8}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
    }
    let bars = "", labels = "";
    for (let h = 0; h < 24; h++) {
      const x = m.l + h * bw + gap / 2, w = bw - gap;
      let base = 0;
      const present = TYPES.filter((t) => (series[t]?.[h] || 0) > 0);
      present.forEach((t, i) => {
        const v = series[t][h];
        const y0 = y(base), y1 = y(base + v);
        const hgt = Math.max(0, y0 - y1 - (i ? 2 : 0));       // 2px gap between stacked segments
        const isTop = i === present.length - 1;
        const r = isTop ? Math.min(4, w / 2, hgt) : 0;
        const yy = y1;
        const d = `M${x} ${yy + hgt} V${yy + r} Q${x} ${yy} ${x + r} ${yy} H${x + w - r} Q${x + w} ${yy} ${x + w} ${yy + r} V${yy + hgt} Z`;
        bars += `<path d="${d}" fill="${seriesFill(t, id)}" opacity="${h > upTo ? 0.35 : 1}"/>`;
        base += v;
      });
      if (h % 3 === 0) labels += `<text x="${x + w / 2}" y="${height - 6}" text-anchor="middle">${String(h).padStart(2, "0")}</text>`;
      bars += `<rect class="bar-hit" x="${m.l + h * bw}" y="${m.t}" width="${bw}" height="${ih}" data-h="${h}" tabindex="-1"/>`;
    }
    host.innerHTML = `
      <svg class="chart" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" role="img"
           aria-label="${esc(caption)}. Highest hour: ${totals.indexOf(Math.max(...totals))}:00 with ${Math.max(...totals)} violations.">
        ${patternDefs(id)}
        <g class="grid">${grid}</g>${bars}${labels}
        <line x1="${m.l}" x2="${width - m.r}" y1="${y(0)}" y2="${y(0)}" stroke="var(--border-strong)"/>
      </svg>
      <div class="chart-tip" hidden></div>`;
    const tip = host.querySelector(".chart-tip");
    host.querySelectorAll(".bar-hit").forEach((hit) => {
      hit.addEventListener("mouseenter", () => {
        const h = Number(hit.dataset.h);
        tip.innerHTML = `<strong>${String(h).padStart(2, "0")}:00 – ${String(h).padStart(2, "0")}:59</strong>
          ${TYPES.map((t) => `<div class="row"><span>${esc(TYPE_META[t].label)}</span><span>${num(series[t]?.[h] || 0)}</span></div>`).join("")}
          <div class="row"><span>Total</span><strong>${num(totals[h])}</strong></div>`;
        tip.hidden = false;
        const bx = Number(hit.getAttribute("x"));
        const left = Math.min(Math.max(0, bx - 60), width - 170);
        tip.style.left = `${left}px`;
        tip.style.top = `${Math.max(0, y(totals[h]) - 120)}px`;
      });
      hit.addEventListener("mouseleave", () => { tip.hidden = true; });
    });
  }

  draw();
  if (host._ro) host._ro.disconnect();
  host._ro = new ResizeObserver(() => draw());
  host._ro.observe(host);
  return { totals, redraw: draw };
}

/** A plain table with the same numbers (for screen readers, print and "table view"). */
export function hoursTable(series) {
  const rows = Array.from({ length: 24 }, (_, h) => h).filter((h) => TYPES.some((t) => series[t]?.[h]));
  if (!rows.length) return `<p class="muted">No violations in this period.</p>`;
  return `<div class="table-wrap"><table class="table"><thead><tr><th>Hour</th>
    ${TYPES.map((t) => `<th class="num">${esc(TYPE_META[t].label)}</th>`).join("")}<th class="num">Total</th></tr></thead>
    <tbody>${rows.map((h) => `<tr><td>${String(h).padStart(2, "0")}:00</td>
      ${TYPES.map((t) => `<td class="num">${num(series[t][h])}</td>`).join("")}
      <td class="num">${num(TYPES.reduce((s, t) => s + series[t][h], 0))}</td></tr>`).join("")}</tbody></table></div>`;
}

/** One KPI tile: icon + label, big number with a 24-hour sparkline, change vs yesterday. */
export function kpiTile({ key, label, iconSvg, value, deltaHtml, spark }) {
  return `<article class="card kpi" data-kpi="${esc(key)}" aria-label="${esc(label)}">
    <div class="kpi-head">${iconSvg}${esc(label)}</div>
    <div class="kpi-main"><div class="kpi-value" data-kpi-value>${value}</div>${spark}</div>
    <div class="kpi-foot" data-kpi-delta>${deltaHtml}</div>
  </article>`;
}
