// Incident detail drawer: snapshot, details, status workflow (acknowledge / resolve with a note),
// previous / next. One drawer is reused wherever an incident is opened.
import { api } from "./api.js";
import { icon } from "./icons.js";
import { emit } from "./store.js";
import {
  createDrawer, emptyState, esc, longDate, relTime, severityText, skeletonLines, statusChip, timeOf, toast,
  typeChip, TYPE_META,
} from "./ui.js";

let drawer = null;
let current = null;        // the incident shown
let order = null;          // ids of the list it was opened from (for previous / next)
let busy = false;

function neighbours() {
  if (order && current) {
    const i = order.indexOf(current.id);
    if (i !== -1) return { prev: i > 0 ? order[i - 1] : null, next: i < order.length - 1 ? order[i + 1] : null };
  }
  return { prev: current ? current.next_id : null, next: current ? current.prev_id : null };   // newest first
}

function render() {
  const it = current;
  const m = TYPE_META[it.type] || { label: it.label, icon: "info" };
  drawer.titleEl.textContent = `Incident #${it.id}`;
  const img = it.snapshot
    ? `<a href="${esc(it.snapshot)}" target="_blank" rel="noopener" title="Open the full-size snapshot">
         <img src="${esc(it.snapshot)}?w=960" alt="Snapshot of ${esc(m.label.toLowerCase())}, worker ${esc(it.track_id)}, with the worker's box marked"
              style="width:100%;border-radius:var(--r-md);aspect-ratio:16/9;object-fit:contain;background:#070B14"></a>`
    : `<div class="card">${emptyState({ iconName: "camera", title: "No snapshot saved", text: "The image file is missing from the snapshots folder." })}</div>`;
  const updated = it.status_updated_at ? `${relTime(it.status_updated_at)} (${esc(it.status_updated_at)})` : "Not yet";
  drawer.body.innerHTML = `
    ${img}
    <div class="btn-group">${typeChip(it.type)}<span class="chip">${severityText(it.type)}</span>${statusChip(it.status)}
      ${it.fake ? '<span class="chip chip-fake">Sample data</span>' : ""}</div>
    <dl class="meta-list">
      <dt>Time</dt><dd><time datetime="${esc(it.ts)}">${esc(longDate(it.ts.slice(0, 10)))}, ${esc(timeOf(it.ts))}</time>
        <span class="muted"> · ${esc(relTime(it.ts))}</span></dd>
      <dt>Worker</dt><dd>#${esc(it.track_id)} <span class="muted">(tracking number on the video)</span></dd>
      <dt>Camera</dt><dd>${esc(it.camera)}</dd>
      <dt>Violation</dt><dd>${esc(m.label)}</dd>
      <dt>Status changed</dt><dd>${updated}</dd>
      ${it.note ? `<dt>Note</dt><dd style="white-space:pre-wrap">${esc(it.note)}</dd>` : ""}
    </dl>
    <section class="status-box" aria-labelledby="status-h">
      <h3 id="status-h">Response</h3>
      <div class="field"><label for="status-note">Note <span class="muted">(optional)</span></label>
        <textarea id="status-note" class="input" maxlength="500" placeholder="What was done? For example: spoke to the worker, barrier repaired.">${esc(it.note)}</textarea>
        <span class="help" id="note-count" aria-live="polite">${it.note.length} / 500</span></div>
      <div class="btn-group" id="status-actions">
        ${it.status !== "acknowledged" && it.status !== "resolved" ? `<button class="btn btn-primary" data-status="acknowledged">${icon("check")}Acknowledge <kbd class="kbd">a</kbd></button>` : ""}
        ${it.status !== "resolved" ? `<button class="btn btn-good" data-status="resolved">${icon("check")}Resolve <kbd class="kbd">r</kbd></button>` : ""}
        ${it.status !== "open" ? `<button class="btn" data-status="open">${icon("undo")}Reopen</button>` : ""}
        ${it.status === "resolved" ? `<button class="btn" data-status="resolved" data-note-only>Save note</button>` : ""}
      </div>
    </section>`;
  const { prev, next } = neighbours();
  drawer.foot.innerHTML = `
    <button class="btn" data-nav="${prev ?? ""}" ${prev ? "" : "disabled"} aria-label="Previous incident (k)">${icon("chevron-left")}Previous</button>
    <button class="btn" data-nav="${next ?? ""}" ${next ? "" : "disabled"} aria-label="Next incident (j)">Next${icon("chevron-right")}</button>
    <span style="flex:1"></span>
    ${it.snapshot ? `<a class="btn btn-ghost" href="${esc(it.snapshot)}" download>${icon("download")}Snapshot</a>` : ""}`;
  const note = drawer.body.querySelector("#status-note");
  note.addEventListener("input", () => { drawer.body.querySelector("#note-count").textContent = `${note.value.length} / 500`; });
}

async function load(id) {
  drawer.body.innerHTML = `<span class="skeleton" style="aspect-ratio:16/9;width:100%"></span>${skeletonLines(5)}`;
  try {
    current = await api.get(`/api/incidents/${id}`);
    render();
  } catch (e) {
    drawer.body.innerHTML = emptyState({ iconName: "info", title: "Could not open this incident", text: e.message });
    drawer.foot.innerHTML = "";
  }
}

export async function setStatus(id, status, note) {
  const item = await api.post(`/api/incidents/${id}/status`, { status, note });
  emit("incident-updated", item);
  return item;
}

async function act(status, noteOnly = false) {
  if (busy || !current) return;
  busy = true;
  const note = drawer.body.querySelector("#status-note")?.value ?? current.note;
  try {
    current = { ...current, ...(await setStatus(current.id, status, note)) };
    const words = { acknowledged: "acknowledged", resolved: "resolved", open: "reopened" };
    toast({ title: noteOnly ? `Note saved on incident #${current.id}` : `Incident #${current.id} ${words[status]}`, tone: status === "resolved" ? "good" : "info", timeout: 2500 });
    render();
  } catch (e) {
    toast({ title: "Status not saved", body: e.message, tone: "warning" });
  } finally {
    busy = false;
  }
}

function go(direction) {
  const { prev, next } = neighbours();
  const id = direction === "next" ? next : prev;
  if (id) load(id);
}

export function openIncident(id, { list = null } = {}) {
  if (!drawer) {
    drawer = createDrawer({ title: "Incident", labelledBy: "incident-title", onClose: () => { current = null; } });
    drawer.el.addEventListener("click", (e) => {
      const s = e.target.closest("[data-status]");
      if (s) act(s.dataset.status, s.hasAttribute("data-note-only"));
      const n = e.target.closest("[data-nav]");
      if (n && n.dataset.nav) load(Number(n.dataset.nav));
    });
    drawer.el.addEventListener("keydown", (e) => {
      if (e.target.tagName === "TEXTAREA" || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "j") { e.preventDefault(); go("next"); }
      else if (e.key === "k") { e.preventDefault(); go("prev"); }
      else if (e.key === "a" && current && current.status === "open") { e.preventDefault(); act("acknowledged"); }
      else if (e.key === "r" && current && current.status !== "resolved") { e.preventDefault(); act("resolved"); }
    });
  }
  order = list;
  drawer.open();
  load(id);
}

export function closeIncident() { if (drawer) drawer.close(); }
export function drawerOpen() { return !!(drawer && drawer.isOpen); }
