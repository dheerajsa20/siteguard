// Zones editor: draw, move, edit and delete danger-zone polygons on the live frame, then save.
// Points are in video pixels, exactly as main.py and zones.json use them.
import { api } from "../api.js";
import { icon } from "../icons.js";
import { state } from "../store.js";
import { $, emptyState, esc, toast } from "../ui.js";

const MAX_ZONES = 20;

function segmentsCross(a, b, c, d) {
  const o = (p, q, r) => Math.sign((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]));
  return o(a, b, c) * o(a, b, d) < 0 && o(c, d, a) * o(c, d, b) < 0;
}
function selfCrossing(pts) {
  const n = pts.length;
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      if (Math.abs(i - j) <= 1 || (i === 0 && j === n - 1)) continue;          // neighbouring edges
      if (segmentsCross(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n])) return true;
    }
  }
  return false;
}
function centroid(pts) {
  const s = pts.reduce((a, p) => [a[0] + p[0], a[1] + p[1]], [0, 0]);
  return [s[0] / pts.length, s[1] / pts.length];
}

export async function mount(root, ctx) {
  let camera = state.camera || state.defaultCamera;
  let W = 1280, H = 720, frameKnown = false;
  let zones = [], saved = "[]";
  let sel = { z: -1, v: -1 };
  let drawing = null;                 // points of the zone being drawn
  let cursor = null;
  let drag = null;
  const undo = [];
  let alive = true;

  root.innerHTML = `
    <div class="page-head">
      <div><h1>Danger zones</h1><p>Workers whose feet enter a zone raise a danger-zone alarm. Changes reach <code>main.py</code> within a second of saving.</p></div>
      <div class="btn-group">
        <label class="visually-hidden" for="zone-cam">Camera</label>
        <select id="zone-cam" class="select" style="width:auto"></select>
        <span class="chip" id="dirty" hidden>${icon("pencil")}Unsaved changes</span>
        <button class="btn" id="z-undo" disabled>${icon("undo")}Undo</button>
        <button class="btn" id="z-discard" disabled>Discard</button>
        <button class="btn btn-primary" id="z-save" disabled>${icon("check")}Save zones</button>
      </div>
    </div>
    <div id="z-errors"></div>
    <div class="zones-layout">
      <section class="card zone-stage-card" aria-label="Zone drawing area">
        <div class="card-head">
          <div class="btn-group">
            <button class="btn btn-sm" id="z-new">${icon("plus", "icon icon-sm")}New zone <kbd class="kbd">n</kbd></button>
            <button class="btn btn-sm btn-ghost" id="z-refresh" title="Load the newest camera picture">${icon("refresh", "icon icon-sm")}Refresh picture</button>
          </div>
          <span class="sub" id="z-mode" aria-live="polite"></span>
        </div>
        <div class="zone-stage" id="stage">
          <img id="z-frame" alt="Current camera picture" draggable="false">
          <svg id="z-svg" role="application" aria-label="Zone editor. Use the handles to edit points." tabindex="0"></svg>
          <div class="zone-noframe" id="z-noframe" hidden></div>
        </div>
      </section>
      <aside class="card zone-side" aria-labelledby="zl-title">
        <div class="card-head"><h2 id="zl-title">Zones</h2><span class="sub" id="z-count"></span></div>
        <ul class="zone-list" id="z-list"></ul>
        <div class="card-foot zone-help">
          <strong>How to edit</strong>
          <ul>
            <li><b>New zone:</b> click points around the area; click the first point, double-click or press <kbd class="kbd">Enter</kbd> to finish.</li>
            <li><b>Move</b> a point or a whole zone by dragging it. Arrow keys move the selected point (<kbd class="kbd">Shift</kbd> = 10 px).</li>
            <li><b>Add a point:</b> drag a small “+” on an edge. <b>Remove a point:</b> select it and press <kbd class="kbd">Delete</kbd>.</li>
            <li><kbd class="kbd">Esc</kbd> stops drawing · <kbd class="kbd">Ctrl</kbd>+<kbd class="kbd">Z</kbd> undo.</li>
          </ul>
        </div>
      </aside>
    </div>`;

  const svg = $("#z-svg", root), img = $("#z-frame", root), stage = $("#stage", root);

  // ---------------------------------------------------------------- state helpers
  const json = () => JSON.stringify(zones);
  const dirty = () => json() !== saved;
  function remember() { undo.push(json()); if (undo.length > 100) undo.shift(); }
  function changed() {
    const d = dirty();
    $("#dirty", root).hidden = !d;
    $("#z-save", root).disabled = !d;
    $("#z-discard", root).disabled = !d;
    $("#z-undo", root).disabled = !undo.length;
    render();
  }
  function scale() { return (svg.clientWidth || W) / W; }
  function toFrame(e) {
    const p = svg.createSVGPoint();
    p.x = e.clientX; p.y = e.clientY;
    const q = p.matrixTransform(svg.getScreenCTM().inverse());
    return [Math.round(Math.max(0, Math.min(W - 1, q.x))), Math.round(Math.max(0, Math.min(H - 1, q.y)))];
  }

  // ---------------------------------------------------------------- rendering
  function render() {
    const s = scale(), r = 7 / s, fs = 13 / s;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    let out = "";
    zones.forEach((z, i) => {
      const bad = selfCrossing(z.points);
      const selected = sel.z === i;
      const [cx, cy] = centroid(z.points);
      out += `<g class="z${selected ? " sel" : ""}${bad ? " bad" : ""}" data-z="${i}">
        <polygon points="${z.points.map((p) => p.join(",")).join(" ")}" data-poly="${i}"/>
        <text x="${cx}" y="${cy}" text-anchor="middle" style="font-size:${fs}px">${esc(z.name)}${bad ? " ⚠" : ""}</text></g>`;
    });
    const z = zones[sel.z];
    if (z && !drawing) {
      z.points.forEach((p, k) => {                 // "+" handles in the middle of each edge
        const q = z.points[(k + 1) % z.points.length];
        out += `<circle class="mid" cx="${(p[0] + q[0]) / 2}" cy="${(p[1] + q[1]) / 2}" r="${r * 0.7}" data-mid="${k}"/>`;
      });
      z.points.forEach((p, k) => {
        out += `<circle class="handle${sel.v === k ? " on" : ""}" cx="${p[0]}" cy="${p[1]}" r="${r}" data-v="${k}" tabindex="0"
          role="button" aria-label="${esc(z.name)}, point ${k + 1} of ${z.points.length}, x ${p[0]}, y ${p[1]}"/>`;
      });
    }
    if (drawing) {
      const pts = cursor ? [...drawing, cursor] : drawing;
      out += `<polyline class="drawing" points="${pts.map((p) => p.join(",")).join(" ")}"/>`;
      drawing.forEach((p, k) => { out += `<circle class="handle${k === 0 && drawing.length >= 3 ? " first" : ""}" cx="${p[0]}" cy="${p[1]}" r="${k === 0 ? r * 1.3 : r * 0.8}"/>`; });
    }
    svg.innerHTML = out;
    svg.classList.toggle("is-drawing", !!drawing);
    $("#z-mode", root).textContent = drawing
      ? `Drawing: ${drawing.length} point${drawing.length === 1 ? "" : "s"}. ${drawing.length >= 3 ? "Click the first point or press Enter to finish." : "Click to add points."}`
      : sel.z >= 0 ? `Selected: ${zones[sel.z].name}` : `${W} × ${H} px${frameKnown ? "" : " (assumed)"}`;
    renderList();
    if (sel.v >= 0) {
      const h = svg.querySelector(`[data-v="${sel.v}"]`);
      if (h && document.activeElement && document.activeElement.closest && document.activeElement.closest("#z-svg")) h.focus();
    }
  }

  function renderList() {
    $("#z-count", root).textContent = `${zones.length} of ${MAX_ZONES}`;
    const list = $("#z-list", root);
    if (!zones.length) {
      list.innerHTML = `<li>${emptyState({ iconName: "zone", title: "No danger zones yet", text: "Press “New zone” and click around the dangerous area on the picture." })}</li>`;
      return;
    }
    const focusedName = document.activeElement && document.activeElement.dataset && document.activeElement.dataset.name;
    list.innerHTML = zones.map((z, i) => `
      <li class="zone-item${sel.z === i ? " sel" : ""}" data-select="${i}">
        <span class="zone-swatch" aria-hidden="true"></span>
        <div class="field" style="flex:1"><label class="visually-hidden" for="zn-${i}">Name of zone ${i + 1}</label>
          <input class="input" id="zn-${i}" data-name="${i}" value="${esc(z.name)}" maxlength="40"></div>
        <span class="muted small nowrap">${z.points.length} pts${selfCrossing(z.points) ? ` · <span style="color:var(--critical)">edges cross</span>` : ""}</span>
        <button class="btn btn-ghost btn-icon btn-sm" data-delete="${i}" aria-label="Delete ${esc(z.name)}" title="Delete zone">${icon("trash", "icon icon-sm")}</button>
      </li>`).join("");
    if (focusedName !== undefined) {
      const inp = list.querySelector(`[data-name="${focusedName}"]`);
      if (inp) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
    }
  }

  // ---------------------------------------------------------------- loading and saving
  async function loadCameras() {
    const sel2 = $("#zone-cam", root);
    const cams = state.cameras.length ? state.cameras : [camera];
    sel2.innerHTML = cams.map((c) => `<option ${c === camera ? "selected" : ""}>${esc(c)}</option>`).join("");
  }

  async function loadFrame() {
    $("#z-noframe", root).hidden = true;
    img.hidden = false;
    img.src = `/api/frame?t=${Date.now()}`;
  }
  img.addEventListener("load", () => { stage.classList.add("has-frame"); });
  img.addEventListener("error", () => {
    img.hidden = true;
    stage.classList.remove("has-frame");
    const n = $("#z-noframe", root);
    n.hidden = false;
    n.innerHTML = `${icon("camera", "icon icon-lg")}<strong>No camera picture</strong>
      <p>Start <code>main.py</code> to draw on the real camera view. You can still edit the zones on this ${W} × ${H} grid.</p>`;
  });

  async function loadZones() {
    try {
      const r = await api.get(`/api/zones/${encodeURIComponent(camera)}`);
      if (!alive) return;
      if (r.frame) { W = r.frame.width; H = r.frame.height; frameKnown = true; }
      stage.style.aspectRatio = `${W} / ${H}`;
      zones = r.zones.map((z) => ({ name: z.name, points: z.points.map((p) => [...p]) }));
      saved = json();
      undo.length = 0;
      sel = { z: -1, v: -1 };
      drawing = null;
      $("#z-errors", root).innerHTML = "";
      changed();
    } catch (e) {
      $("#z-errors", root).innerHTML = `<div class="banner banner-critical">${icon("alert")}<p><strong>Could not load zones.</strong> ${esc(e.message)}</p></div>`;
    }
  }

  async function save() {
    if (drawing) finishDrawing();
    const btn = $("#z-save", root);
    btn.disabled = true;
    try {
      const r = await api.put(`/api/zones/${encodeURIComponent(camera)}`, { zones });
      zones = r.zones.map((z) => ({ name: z.name, points: z.points.map((p) => [...p]) }));
      saved = json();
      $("#z-errors", root).innerHTML = "";
      toast({ title: "Zones saved", body: `${zones.length} zone${zones.length === 1 ? "" : "s"} for ${camera}. main.py uses them within a second.`, tone: "good" });
      changed();
    } catch (e) {
      const list = e.details && e.details.length ? `<ul>${e.details.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "";
      $("#z-errors", root).innerHTML = `<div class="banner banner-critical" role="alert">${icon("alert")}<div><p><strong>Not saved.</strong> ${list ? "Fix these and save again:" : esc(e.message)}</p>${list}</div></div>`;
      btn.disabled = false;
    }
  }

  // ---------------------------------------------------------------- drawing
  function startDrawing() {
    if (zones.length >= MAX_ZONES) { toast({ title: `At most ${MAX_ZONES} zones per camera`, tone: "warning" }); return; }
    drawing = [];
    sel = { z: -1, v: -1 };
    svg.focus();
    render();
  }
  function finishDrawing() {
    if (!drawing) return;
    if (drawing.length >= 3) {
      remember();
      zones.push({ name: `Zone ${zones.length + 1}`, points: drawing });
      sel = { z: zones.length - 1, v: -1 };
    } else if (drawing.length) {
      toast({ title: "A zone needs at least 3 points", tone: "warning", timeout: 2500 });
    }
    drawing = null;
    cursor = null;
    changed();
    // focus the new zone's name after the browser has finished its own mouse-down focus change
    setTimeout(() => {
      const inp = root.querySelector(`[data-name="${sel.z}"]`);
      if (inp) { inp.focus(); inp.select(); }
    }, 0);
  }

  svg.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const pt = toFrame(e);
    if (drawing) {
      const first = drawing[0];
      const near = first && Math.hypot(first[0] - pt[0], first[1] - pt[1]) < 12 / scale();
      if (near && drawing.length >= 3) finishDrawing();
      else { drawing.push(pt); render(); }
      return;
    }
    const t = e.target;
    if (t.dataset.v !== undefined) {
      sel.v = Number(t.dataset.v);
      drag = { kind: "vertex", start: pt, before: json(), moved: false };
    } else if (t.dataset.mid !== undefined) {
      const k = Number(t.dataset.mid);
      const before = json();
      zones[sel.z].points.splice(k + 1, 0, pt);
      sel.v = k + 1;
      drag = { kind: "vertex", start: pt, before, moved: true };
    } else if (t.dataset.poly !== undefined) {
      sel = { z: Number(t.dataset.poly), v: -1 };
      drag = { kind: "zone", start: pt, orig: zones[sel.z].points.map((p) => [...p]), before: json(), moved: false };
    } else {
      sel = { z: -1, v: -1 };
    }
    if (drag) svg.setPointerCapture(e.pointerId);
    render();
  });
  svg.addEventListener("pointermove", (e) => {
    const pt = toFrame(e);
    if (drawing) { cursor = pt; render(); return; }
    if (!drag) return;
    if (!drag.moved && Math.hypot(pt[0] - drag.start[0], pt[1] - drag.start[1]) < 3 / scale()) return;
    drag.moved = true;
    const z = zones[sel.z];
    if (drag.kind === "vertex") z.points[sel.v] = pt;
    else {
      let dx = pt[0] - drag.start[0], dy = pt[1] - drag.start[1];
      const xs = drag.orig.map((p) => p[0]), ys = drag.orig.map((p) => p[1]);
      dx = Math.max(-Math.min(...xs), Math.min(W - 1 - Math.max(...xs), dx));     // keep inside the frame
      dy = Math.max(-Math.min(...ys), Math.min(H - 1 - Math.max(...ys), dy));
      z.points = drag.orig.map((p) => [p[0] + dx, p[1] + dy]);
    }
    render();
  });
  const endDrag = () => {
    if (drag && drag.moved && drag.before !== json()) { undo.push(drag.before); changed(); }
    drag = null;
  };
  svg.addEventListener("pointerup", endDrag);
  svg.addEventListener("pointercancel", endDrag);
  svg.addEventListener("dblclick", (e) => { if (drawing) { e.preventDefault(); drawing.pop(); finishDrawing(); } });
  svg.addEventListener("focusin", (e) => { if (e.target.dataset.v !== undefined) sel.v = Number(e.target.dataset.v); });

  function onEditorKey(e) {
    if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return false;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
      if (undo.length) { zones = JSON.parse(undo.pop()); sel = { z: -1, v: -1 }; changed(); }
      return true;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return false;
    if (e.key === "n") { startDrawing(); return true; }
    if (e.key === "Escape") { if (drawing) { drawing = null; cursor = null; render(); } else { sel = { z: -1, v: -1 }; render(); } return true; }
    if (e.key === "Enter" && drawing) { finishDrawing(); return true; }
    const z = zones[sel.z];
    if (!z) return false;
    if ((e.key === "Delete" || e.key === "Backspace") && sel.v >= 0) {
      if (z.points.length <= 3) { toast({ title: "A zone needs at least 3 points", body: "Delete the whole zone from the list instead.", tone: "warning", timeout: 3000 }); return true; }
      remember(); z.points.splice(sel.v, 1); sel.v = -1; changed(); return true;
    }
    const step = e.shiftKey ? 10 : 1;
    const d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
    if (d) {
      remember();
      const pts = sel.v >= 0 ? [z.points[sel.v]] : z.points;
      for (const p of pts) { p[0] = Math.max(0, Math.min(W - 1, p[0] + d[0])); p[1] = Math.max(0, Math.min(H - 1, p[1] + d[1])); }
      changed();
      return true;
    }
    return false;
  }
  root.addEventListener("keydown", (e) => { if (onEditorKey(e)) { e.preventDefault(); e.stopPropagation(); } });

  // ---------------------------------------------------------------- list and toolbar
  root.addEventListener("click", (e) => {
    const t = e.target;
    const del = t.closest("[data-delete]");
    if (del) {
      const i = Number(del.dataset.delete);
      remember(); zones.splice(i, 1); sel = { z: -1, v: -1 }; changed();
      toast({ title: "Zone deleted", body: "Not saved yet. Use Undo to bring it back.", tone: "info", timeout: 3000 });
      return;
    }
    const item = t.closest("[data-select]");
    if (item && !t.closest("input")) { sel = { z: Number(item.dataset.select), v: -1 }; render(); }
  });
  root.addEventListener("focusin", (e) => {
    const inp = e.target.closest && e.target.closest("[data-name]");
    if (inp && sel.z !== Number(inp.dataset.name)) { sel = { z: Number(inp.dataset.name), v: -1 }; render(); }
  });
  root.addEventListener("input", (e) => {
    const inp = e.target.closest("[data-name]");
    if (!inp) return;
    zones[Number(inp.dataset.name)].name = inp.value;
    $("#dirty", root).hidden = !dirty();
    $("#z-save", root).disabled = !dirty();
    $("#z-discard", root).disabled = !dirty();
    const label = svg.querySelector(`[data-z="${inp.dataset.name}"] text`);
    if (label) label.textContent = inp.value;
  });
  root.addEventListener("change", (e) => { if (e.target.closest("[data-name]")) { undo.push(saved); changed(); } });
  $("#z-new", root).addEventListener("click", startDrawing);
  $("#z-refresh", root).addEventListener("click", loadFrame);
  $("#z-save", root).addEventListener("click", save);
  $("#z-undo", root).addEventListener("click", () => { if (undo.length) { zones = JSON.parse(undo.pop()); sel = { z: -1, v: -1 }; changed(); } });
  $("#z-discard", root).addEventListener("click", () => { zones = JSON.parse(saved); undo.length = 0; sel = { z: -1, v: -1 }; drawing = null; changed(); });
  $("#zone-cam", root).addEventListener("change", (e) => {
    if (dirty() && !confirm("You have unsaved zone changes. Discard them and switch camera?")) { e.target.value = camera; return; }
    camera = e.target.value; loadZones();
  });
  const ro = new ResizeObserver(() => render());
  ro.observe(svg);
  const beforeUnload = (e) => { if (dirty()) { e.preventDefault(); e.returnValue = ""; } };
  window.addEventListener("beforeunload", beforeUnload);

  await loadCameras();
  loadFrame();
  await loadZones();

  return {
    onKey: (e) => onEditorKey(e),
    canLeave: () => !dirty() || confirm("You have unsaved zone changes. Leave without saving?"),
    unmount() {
      alive = false;
      ro.disconnect();
      window.removeEventListener("beforeunload", beforeUnload);
    },
  };
}
