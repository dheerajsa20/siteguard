// Incidents: filterable, sortable, paginated table with keyboard navigation and the detail drawer.
import { api } from "../api.js";
import { icon } from "../icons.js";
import { on, set, state, subscribe } from "../store.js";
import {
  $, debounce, emptyState, errorState, esc, num, relTime, skeletonLines, statusChip, timeOf, toast, typeChip,
  TYPE_META, TYPES, todayISO, addDays,
} from "../ui.js";

const STATUS_TABS = [["", "All"], ["open", "Open"], ["acknowledged", "Acknowledged"], ["resolved", "Resolved"]];
const COLUMNS = [
  { key: "ts", label: "Time" }, { key: "type", label: "Violation" }, { key: "track_id", label: "Worker" },
  { key: "camera", label: "Camera" }, { key: "status", label: "Status" },
];

function readUrl() {
  const q = new URLSearchParams(location.search);
  return {
    types: (q.get("type") || "").split(",").filter((t) => TYPES.includes(t)),
    status: q.get("status") || "",
    from: q.get("from") || state.date,
    to: q.get("to") || state.date,
    q: q.get("q") || "",
    sort: q.get("sort") || "ts",
    order: q.get("order") === "asc" ? "asc" : "desc",
    page: Math.max(0, Number(q.get("page") || 0)),
    size: [25, 50, 100].includes(Number(q.get("size"))) ? Number(q.get("size")) : 50,
    open: q.get("id") ? Number(q.get("id")) : null,
  };
}

export async function mount(root, ctx) {
  const f = readUrl();
  let data = null, selected = 0, alive = true, newCount = 0;
  const offs = [];

  root.innerHTML = `
    <div class="page-head">
      <div><h1>Incidents</h1><p id="inc-sub">Loading…</p></div>
      <div class="btn-group"><a class="btn" id="csv" href="#" download>${icon("download")}Download CSV</a></div>
    </div>
    <div class="card filters" role="search" aria-label="Filter incidents" id="filters">
      <button class="btn btn-sm filters-toggle" id="filters-toggle" type="button" aria-expanded="false" aria-controls="filters">
        ${icon("filter", "icon icon-sm")}<span id="filters-toggle-text">More filters</span></button>
      <div class="filter-row">
        <div class="field grow"><label for="inc-search">Search</label>
          <div class="input-icon">${icon("search")}<input id="inc-search" class="input" type="search" maxlength="40"
            placeholder="Worker number, e.g. 14   ( / )" value="${esc(f.q)}"></div></div>
        <div class="field filter-extra"><label for="inc-from">From</label><input id="inc-from" class="input" type="date" value="${esc(f.from)}" max="${todayISO()}"></div>
        <div class="field filter-extra"><label for="inc-to">To</label><input id="inc-to" class="input" type="date" value="${esc(f.to)}" max="${todayISO()}"></div>
        <div class="field filter-extra"><span class="field-label" id="preset-l">Quick range</span>
          <div class="btn-group" role="group" aria-labelledby="preset-l">
            <button class="btn btn-sm" data-preset="today">Today</button>
            <button class="btn btn-sm" data-preset="7">7 days</button>
            <button class="btn btn-sm" data-preset="30">30 days</button></div></div>
      </div>
      <div class="filter-row filter-extra">
        <div class="field"><span class="field-label" id="type-l">Violation</span>
          <div class="btn-group" role="group" aria-labelledby="type-l">${TYPES.map((t) => `
            <button class="btn btn-sm type-toggle sev-${TYPE_META[t].severity}" data-type="${t}" aria-pressed="${f.types.includes(t)}">
              ${icon(TYPE_META[t].icon, "icon icon-sm")}${TYPE_META[t].label}</button>`).join("")}</div></div>
        <div class="field"><span class="field-label" id="status-l">Status</span>
          <div class="tabs" role="group" aria-labelledby="status-l">${STATUS_TABS.map(([v, l]) =>
            `<button class="tab" data-status="${v}" aria-pressed="${f.status === v}">${l}</button>`).join("")}</div></div>
        <div class="field"><label for="inc-size">Rows</label>
          <select id="inc-size" class="select">${[25, 50, 100].map((n) => `<option ${n === f.size ? "selected" : ""}>${n}</option>`).join("")}</select></div>
        <div class="field filter-reset"><span class="field-label">&nbsp;</span><button class="btn btn-ghost" id="inc-reset">Reset filters</button></div>
      </div>
    </div>
    <div id="new-bar"></div>
    <div class="card">
      <div class="table-wrap incidents-table" id="table-wrap"></div>
      <div class="card-foot pager" id="pager"></div>
    </div>`;

  // ---------------------------------------------------------------- url and data
  function params(extra = {}) {
    return {
      type: f.types.join(","), status: f.status, camera: state.camera, q: f.q.trim(),
      date_from: f.from, date_to: f.to, sort: f.sort, order: f.order,
      limit: f.size, offset: f.page * f.size, ...extra,
    };
  }

  function writeUrl() {
    const q = new URLSearchParams();
    if (f.types.length) q.set("type", f.types.join(","));
    if (f.status) q.set("status", f.status);
    if (f.from !== state.date) q.set("from", f.from);
    if (f.to !== state.date) q.set("to", f.to);
    if (f.q) q.set("q", f.q);
    if (f.sort !== "ts") q.set("sort", f.sort);
    if (f.order !== "desc") q.set("order", f.order);
    if (f.page) q.set("page", f.page);
    if (f.size !== 50) q.set("size", f.size);
    const s = q.toString();
    history.replaceState({}, "", `/incidents${s ? `?${s}` : ""}`);
    const csv = { ...params() };
    delete csv.limit; delete csv.offset; delete csv.sort; delete csv.order;
    $("#csv", root).href = `/api/incidents.csv${api.query(csv)}`;
  }

  async function load({ quiet = false } = {}) {
    if (f.from > f.to) [f.from, f.to] = [f.to, f.from];
    writeUrl();
    if (!quiet) {
      $("#table-wrap", root).innerHTML = `<table class="table"><tbody>${`<tr><td colspan="7">${skeletonLines(1, [70])}</td></tr>`.repeat(8)}</tbody></table>`;
    }
    try {
      const d = await api.get("/api/incidents", params());
      if (!alive) return;
      data = d;
      newCount = 0;
      $("#new-bar", root).innerHTML = "";
      selected = Math.min(selected, Math.max(0, data.items.length - 1));
      renderTable();
    } catch (e) {
      if (!alive) return;
      $("#table-wrap", root).innerHTML = errorState(e.message);
      $("#pager", root).innerHTML = "";
      $("#inc-sub", root).textContent = "Could not load incidents";
    }
  }
  const loadSoon = debounce(() => { f.page = 0; load(); }, 250);

  // ---------------------------------------------------------------- rendering
  function activeFilters() {
    return f.types.length + (f.status ? 1 : 0) + (f.from !== state.date || f.to !== state.date ? 1 : 0);
  }

  function rangeText() {
    if (f.from === f.to) return f.from === todayISO() ? "today" : `on ${f.from}`;
    return `from ${f.from} to ${f.to}`;
  }

  function renderTable() {
    const { items, total } = data;
    const n = activeFilters();
    $("#filters-toggle-text", root).textContent = $("#filters", root).classList.contains("open")
      ? "Fewer filters" : `More filters${n ? ` (${n} active)` : ""}`;
    $("#inc-sub", root).textContent = `${num(total)} incident${total === 1 ? "" : "s"} ${rangeText()}` +
      (state.camera ? ` · ${state.camera}` : " · all cameras");
    const filtered = f.types.length || f.status || f.q;
    if (!items.length) {
      $("#table-wrap", root).innerHTML = filtered
        ? emptyState({ iconName: "filter", title: "No incidents match these filters", text: "Try fewer filters or a longer date range.",
            action: `<button class="btn" data-reset>${icon("refresh")}Reset filters</button>` })
        : emptyState({ iconName: "check", tone: "good", title: f.to === todayISO() && f.from === todayISO() ? "No incidents today" : "No incidents in this period",
            text: f.to === todayISO() ? "All workers compliant." : "Choose another date range." });
      $("#pager", root).innerHTML = "";
      return;
    }
    const head = COLUMNS.map((c) => {
      const sorted = f.sort === c.key;
      const aria = sorted ? (f.order === "asc" ? "ascending" : "descending") : null;
      return `<th scope="col" ${aria ? `aria-sort="${aria}"` : ""}><button data-sort="${c.key}" title="Sort by ${c.label.toLowerCase()}">
        ${c.label}${sorted ? icon(f.order === "asc" ? "arrow-up" : "arrow-down", "icon icon-sm") : ""}</button></th>`;
    }).join("");
    $("#table-wrap", root).innerHTML = `
      <table class="table" aria-label="Incidents" aria-rowcount="${data.total}">
        <thead><tr><th scope="col"><span class="visually-hidden">Snapshot</span></th>${head}<th scope="col"><span class="visually-hidden">Open</span></th></tr></thead>
        <tbody>${items.map((it, i) => `
          <tr class="clickable" data-id="${it.id}" data-index="${i}" tabindex="${i === selected ? 0 : -1}" aria-selected="${i === selected}">
            <td style="width:72px">${it.snapshot ? `<img class="thumb" src="${esc(it.snapshot)}?w=160" alt="" loading="lazy" width="64" height="36">`
              : `<span class="thumb thumb-missing">${icon("camera", "icon icon-sm")}</span>`}</td>
            <td><time datetime="${esc(it.ts)}"><span class="cell-strong">${esc(timeOf(it.ts))}</span>
              <span class="muted small"> ${esc(it.ts.slice(0, 10) === todayISO() ? relTime(it.ts) : it.ts.slice(0, 10))}</span></time></td>
            <td>${typeChip(it.type)} ${it.fake ? '<span class="chip chip-fake">Sample</span>' : ""}</td>
            <td class="cell-strong">#${esc(it.track_id)}</td>
            <td>${esc(it.camera)}</td>
            <td>${statusChip(it.status)}</td>
            <td class="num">${icon("chevron-right", "icon icon-sm")}</td>
          </tr>`).join("")}</tbody>
      </table>`;
    const first = f.page * f.size + 1, last = f.page * f.size + items.length;
    const pages = Math.max(1, Math.ceil(total / f.size));
    $("#pager", root).innerHTML = `
      <span class="muted">${num(first)}–${num(last)} of ${num(total)}</span>
      <span class="muted small hide-narrow">Keys: <kbd class="kbd">j</kbd> <kbd class="kbd">k</kbd> move · <kbd class="kbd">Enter</kbd> open ·
        <kbd class="kbd">a</kbd> acknowledge · <kbd class="kbd">r</kbd> resolve</span>
      <div class="btn-group">
        <button class="btn btn-sm" data-page="-1" ${f.page ? "" : "disabled"}>${icon("chevron-left", "icon icon-sm")}Previous</button>
        <span class="muted small" style="align-self:center">Page ${f.page + 1} of ${num(pages)}</span>
        <button class="btn btn-sm" data-page="1" ${last < total ? "" : "disabled"}>Next${icon("chevron-right", "icon icon-sm")}</button>
      </div>`;
  }

  function rows() { return [...root.querySelectorAll("tbody tr[data-id]")]; }

  function select(i, focus = true) {
    const r = rows();
    if (!r.length) return;
    selected = Math.max(0, Math.min(r.length - 1, i));
    r.forEach((row, k) => {
      row.setAttribute("aria-selected", String(k === selected));
      row.tabIndex = k === selected ? 0 : -1;
    });
    if (focus) { r[selected].focus({ preventScroll: true }); r[selected].scrollIntoView({ block: "nearest" }); }
  }

  function openSelected() {
    const r = rows()[selected];
    if (r) ctx.openIncident(Number(r.dataset.id), data.items.map((i) => i.id));
  }

  async function quickStatus(status) {
    const it = data && data.items[selected];
    if (!it || it.status === status || (status === "acknowledged" && it.status === "resolved")) return;
    try {
      const { setStatus } = await import("../incident-drawer.js");
      await setStatus(it.id, status, it.note);
      toast({ title: `Incident #${it.id} ${status}`, tone: status === "resolved" ? "good" : "info", timeout: 2500 });
    } catch (e) {
      toast({ title: "Status not saved", body: e.message, tone: "warning" });
    }
  }

  // ---------------------------------------------------------------- events
  root.addEventListener("click", (e) => {
    const t = e.target;
    const sortBtn = t.closest("[data-sort]");
    if (sortBtn) {
      const key = sortBtn.dataset.sort;
      if (f.sort === key) f.order = f.order === "asc" ? "desc" : "asc";
      else { f.sort = key; f.order = key === "ts" ? "desc" : "asc"; }
      f.page = 0; load(); return;
    }
    const row = t.closest("tbody tr[data-id]");
    if (row) { select(Number(row.dataset.index), false); openSelected(); return; }
    const typeBtn = t.closest("[data-type]");
    if (typeBtn) {
      const ty = typeBtn.dataset.type;
      f.types = f.types.includes(ty) ? f.types.filter((x) => x !== ty) : [...f.types, ty];
      typeBtn.setAttribute("aria-pressed", String(f.types.includes(ty)));
      f.page = 0; load(); return;
    }
    const st = t.closest("[data-status]");
    if (st) {
      f.status = st.dataset.status;
      root.querySelectorAll("[data-status]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.status === f.status)));
      f.page = 0; load(); return;
    }
    const pg = t.closest("[data-page]");
    if (pg) { f.page = Math.max(0, f.page + Number(pg.dataset.page)); selected = 0; load(); return; }
    const preset = t.closest("[data-preset]");
    if (preset) {
      const today = todayISO();
      f.to = today;
      f.from = preset.dataset.preset === "today" ? today : addDays(today, -(Number(preset.dataset.preset) - 1));
      $("#inc-from", root).value = f.from; $("#inc-to", root).value = f.to;
      f.page = 0; load(); return;
    }
    if (t.closest("[data-reset]") || t.closest("#inc-reset")) { resetFilters(); return; }
    if (t.closest("[data-retry]")) { load(); return; }
    if (t.closest("[data-show-new]")) { f.page = 0; f.sort = "ts"; f.order = "desc"; selected = 0; load(); }
  });

  function resetFilters() {
    Object.assign(f, { types: [], status: "", q: "", from: state.date, to: state.date, page: 0, sort: "ts", order: "desc" });
    $("#inc-search", root).value = "";
    $("#inc-from", root).value = f.from; $("#inc-to", root).value = f.to;
    root.querySelectorAll("[data-type]").forEach((b) => b.setAttribute("aria-pressed", "false"));
    root.querySelectorAll("[data-status]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.status === "")));
    load();
  }

  $("#filters-toggle", root).addEventListener("click", (e) => {
    const box = $("#filters", root);
    const open = box.classList.toggle("open");
    e.currentTarget.setAttribute("aria-expanded", String(open));
    const n = activeFilters();
    $("#filters-toggle-text", root).textContent = open ? "Fewer filters" : `More filters${n ? ` (${n} active)` : ""}`;
  });
  $("#inc-search", root).addEventListener("input", (e) => { f.q = e.target.value; loadSoon(); });
  $("#inc-from", root).addEventListener("change", (e) => { f.from = e.target.value || state.date; loadSoon(); });
  $("#inc-to", root).addEventListener("change", (e) => { f.to = e.target.value || state.date; loadSoon(); });
  $("#inc-size", root).addEventListener("change", (e) => { f.size = Number(e.target.value); f.page = 0; load(); });
  root.addEventListener("keydown", (e) => {
    const row = e.target.closest && e.target.closest("tbody tr[data-id]");
    if (!row) return;
    if (e.key === "ArrowDown") { e.preventDefault(); select(selected + 1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); select(selected - 1); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openSelected(); }
  });

  offs.push(on("incident", (item) => {
    // do not move rows under the user's cursor: offer to show new incidents instead
    if (f.page !== 0 || f.sort !== "ts" || f.order !== "desc") return;
    if (item.ts.slice(0, 10) < f.from || item.ts.slice(0, 10) > f.to) return;
    if ((f.types.length && !f.types.includes(item.type)) || (state.camera && item.camera !== state.camera)) return;
    if (f.status && f.status !== "open") return;
    newCount += 1;
    $("#new-bar", root).innerHTML = `<button class="btn new-pill" data-show-new>${icon("arrow-up", "icon icon-sm")}
      ${newCount} new incident${newCount === 1 ? "" : "s"} · Show</button>`;
  }));
  const refreshQuiet = debounce(() => load({ quiet: true }), 300);
  offs.push(on("incident-updated", () => refreshQuiet()));
  offs.push(on("summary", () => { if (!newCount) refreshQuiet(); }));
  offs.push(subscribe((changes) => {
    if ("camera" in changes) { f.page = 0; load(); }
    if ("date" in changes) {
      f.from = f.to = state.date;
      $("#inc-from", root).value = f.from; $("#inc-to", root).value = f.to;
      f.page = 0; load();
    }
  }));

  await load();
  if (f.open) ctx.openIncident(f.open, data ? data.items.map((i) => i.id) : null);

  return {
    focusSearch() { const s = $("#inc-search", root); s.focus(); s.select(); },
    onKey(e) {
      if (document.querySelector(".drawer.open")) return false;          // the drawer has its own keys
      if (!data || !data.items.length) return false;
      if (e.key === "j") { select(selected + 1); return true; }
      if (e.key === "k") { select(selected - 1); return true; }
      if (e.key === "Enter") { openSelected(); return true; }
      if (e.key === "a") { quickStatus("acknowledged"); return true; }
      if (e.key === "r") { quickStatus("resolved"); return true; }
      return false;
    },
    unmount() { alive = false; offs.forEach((off) => off()); },
  };
}
