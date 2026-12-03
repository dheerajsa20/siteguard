// Settings: the safe subset of config.py that the console may change (stored in settings.json).
import { api } from "../api.js";
import { icon } from "../icons.js";
import { $, errorState, esc, skeletonLines, toast, TYPE_META, TYPES } from "../ui.js";

const NUMBERS = [
  { key: "PERSIST_SEC", label: "Missing helmet or vest must last", unit: "seconds", min: 0.5, max: 30, step: 0.5,
    help: "A worker must be without a helmet or vest for this long before an alarm (if the model loses them for under 0.7 s, the time keeps running). Higher = fewer false alarms; lower = faster alarms." },
  { key: "INSTANT_CONF", label: "Alarm at once when the model is this sure", unit: "0.50 – 1.00", min: 0.5, max: 1, step: 0.05,
    help: "When the model sees a bare head or a missing vest with at least this confidence (in two checks in a row), the alarm goes off at once without waiting. 1.00 = never at once. 0.75 is a good start." },
  { key: "ZONE_PERSIST_SEC", label: "Danger-zone entry must last", unit: "seconds", min: 0, max: 10, step: 0.1,
    help: "How long a worker's feet must be inside a danger zone before the alarm. Keep it short: entering a zone is critical." },
  { key: "COOLDOWN_SEC", label: "Do not repeat an alarm for", unit: "seconds", min: 5, max: 3600, step: 5,
    help: "After an alarm, the same worker is not alarmed again for the same thing within this time, so sirens do not repeat every second." },
  { key: "ALARM_REPEAT", label: "Play each alarm", unit: "times", min: 1, max: 5, step: 1,
    help: "How many times the siren and the voice messages are played for one alarm, so workers do not miss it. 3 is a good start." },
  { key: "ALARM_GAP_SEC", label: "Quiet time after an alarm sound", unit: "seconds", min: 0, max: 600, step: 5,
    help: "After the speaker plays an alarm, it stays quiet this long, even if more alerts come in (they are still saved and shown here). 20 s = at most 3 alarm sounds a minute." },
  { key: "CONF", label: "Detection confidence", unit: "0.10 – 0.95", min: 0.1, max: 0.95, step: 0.05,
    help: "How sure the model must be before it counts a person, helmet or vest. Higher = fewer false detections but more missed ones. 0.40 is a good start." },
];

export async function mount(root, ctx) {
  let data = null, values = null, alive = true;
  root.innerHTML = `
    <div class="page-head"><div><h1>Settings</h1>
      <p>Detection and alert settings for this laptop. They are saved in <code>settings.json</code>; other settings stay in <code>config.py</code>.</p></div></div>
    <div id="s-body"><div class="card card-body">${skeletonLines(8)}</div></div>`;

  const dirty = () => data && JSON.stringify(values) !== JSON.stringify(data.values);

  function render(errors = {}) {
    const langs = data.languages;
    const order = [...values.LANGS, ...langs.map((l) => l.code).filter((c) => !values.LANGS.includes(c))];
    $("#s-body", root).innerHTML = `
      <form id="s-form" class="settings" novalidate>
        <section class="card" aria-labelledby="s-rules">
          <div class="card-head"><h2 id="s-rules">Detection timing</h2></div>
          <div class="card-body settings-grid">${NUMBERS.map((n) => `
            <div class="field">
              <label for="f-${n.key}">${esc(n.label)}</label>
              <div class="input-unit"><input class="input" id="f-${n.key}" data-key="${n.key}" type="number" inputmode="decimal"
                min="${n.min}" max="${n.max}" step="${n.step}" value="${values[n.key]}" aria-describedby="h-${n.key}${errors[n.key] ? ` e-${n.key}` : ""}"
                ${errors[n.key] ? 'aria-invalid="true"' : ""}><span class="muted small">${esc(n.unit)}</span></div>
              <span class="help" id="h-${n.key}">${esc(n.help)} Default: ${data.defaults[n.key]}.</span>
              ${errors[n.key] ? `<span class="error-text" id="e-${n.key}">${esc(errors[n.key])}</span>` : ""}
            </div>`).join("")}</div>
        </section>

        <section class="card" aria-labelledby="s-fall">
          <div class="card-head"><h2 id="s-fall">Fall detection</h2></div>
          <div class="card-body settings-phone">
            <label class="switch"><input type="checkbox" id="f-FALL" ${values.FALL_ENABLED ? "checked" : ""}>
              <span class="track"></span><span>Raise an alarm when a worker falls</span></label>
            <p class="help">A fall needs the back <strong>and</strong> the legs to go flat within about a second and stay
              down, so bending over to work does not count. If a camera angle still gives false fall alarms, switch this
              off; helmet, vest and danger-zone alarms keep working.</p>
          </div>
        </section>

        <section class="card" aria-labelledby="s-voice">
          <div class="card-head"><h2 id="s-voice">Voice alerts</h2><span class="sub">Played in this order after the siren</span></div>
          <div class="card-body">
            <ul class="lang-list" aria-describedby="lang-help">${order.map((code, i) => {
              const l = langs.find((x) => x.code === code);
              const on = values.LANGS.includes(code);
              const pos = values.LANGS.indexOf(code);
              return `<li class="lang-item${on ? " on" : ""}">
                <label class="checkbox"><input type="checkbox" data-lang="${code}" ${on ? "checked" : ""}>
                  <span><strong>${esc(l.name)}</strong> <span class="muted small">(${code})</span></span></label>
                ${l.has_clips ? "" : `<span class="chip" title="Record ${code} clips: see audio/README.txt">${icon("info")}Voice clips missing</span>`}
                <span class="lang-order muted small">${on ? `Plays ${["first", "second", "third", "fourth"][pos]}` : "Off"}</span>
                <div class="btn-group">
                  <button type="button" class="btn btn-sm btn-icon" data-move="${code}" data-dir="-1" ${on && pos > 0 ? "" : "disabled"} aria-label="Play ${esc(l.name)} earlier">${icon("arrow-up", "icon icon-sm")}</button>
                  <button type="button" class="btn btn-sm btn-icon" data-move="${code}" data-dir="1" ${on && pos < values.LANGS.length - 1 ? "" : "disabled"} aria-label="Play ${esc(l.name)} later">${icon("arrow-down", "icon icon-sm")}</button>
                </div></li>`;
            }).join("")}</ul>
            <p class="help" id="lang-help">Choose 1 to 4 languages. A language without recorded clips plays only the siren; record them as described in <code>audio/README.txt</code>.</p>
            ${errors.LANGS ? `<p class="error-text">${esc(errors.LANGS)}</p>` : ""}
          </div>
        </section>

        <section class="card" aria-labelledby="s-phone">
          <div class="card-head"><h2 id="s-phone">Phone alerts (Telegram)</h2></div>
          <div class="card-body settings-phone">
            <label class="switch"><input type="checkbox" id="f-TELEGRAM" ${values.TELEGRAM_ENABLED ? "checked" : ""}>
              <span class="track"></span><span>Send a photo to Telegram when a worker is caught</span></label>
            <fieldset class="type-checks"><legend class="small">Send for</legend>${TYPES.map((t) => `
              <label class="checkbox"><input type="checkbox" data-tgtype="${t}" ${values.TELEGRAM_TYPES.includes(t) ? "checked" : ""}
                ${values.TELEGRAM_ENABLED ? "" : "disabled"}><span>${esc(TYPE_META[t].label)}</span></label>`).join("")}
            </fieldset>
            <p class="help">${data.telegram_configured
              ? `${icon("check", "icon icon-sm")} Telegram is set up in <code>.env</code>. The token is never shown here.`
              : `Telegram is <strong>not set up</strong>: add <code>TELEGRAM_TOKEN</code> and <code>TELEGRAM_CHAT_ID</code> to the <code>.env</code> file (see README, “Telegram alerts”). Without them nothing is sent, even when this is on.`}</p>
          </div>
        </section>
      </form>
      <div class="settings-bar" role="region" aria-label="Save settings">
        <p class="muted small">${icon("info", "icon icon-sm")} ${esc(data.note)} ${data.saved ? "" : "Now using the defaults from config.py."}</p>
        <div class="btn-group">
          <button class="btn" id="s-reset" type="button">Reset to defaults</button>
          <button class="btn btn-primary" id="s-save" type="button" ${dirty() ? "" : "disabled"}>${icon("check")}Save settings</button>
        </div>
      </div>`;
  }

  async function load() {
    try {
      data = await api.get("/api/settings");
      if (!alive) return;
      values = JSON.parse(JSON.stringify(data.values));
      render();
    } catch (e) {
      if (alive) $("#s-body", root).innerHTML = `<div class="card">${errorState(e.message)}</div>`;
    }
  }

  function updateSaveButton() { const b = $("#s-save", root); if (b) b.disabled = !dirty(); }

  function check() {
    const errors = {};
    for (const n of NUMBERS) {
      const v = values[n.key];
      if (typeof v !== "number" || Number.isNaN(v)) errors[n.key] = "Enter a number.";
      else if (v < n.min || v > n.max) errors[n.key] = `Must be between ${n.min} and ${n.max}.`;
    }
    if (!values.LANGS.length) errors.LANGS = "Choose at least one language.";
    return errors;
  }

  root.addEventListener("input", (e) => {
    const k = e.target.dataset && e.target.dataset.key;
    if (k) { values[k] = e.target.value === "" ? NaN : Number(e.target.value); updateSaveButton(); }
  });
  root.addEventListener("change", (e) => {
    const t = e.target;
    if (t.dataset.lang) {
      const code = t.dataset.lang;
      values.LANGS = t.checked ? [...values.LANGS, code] : values.LANGS.filter((c) => c !== code);
      render(check().LANGS ? { LANGS: check().LANGS } : {});
      root.querySelector(`[data-lang="${code}"]`)?.focus();
      updateSaveButton();
    }
    if (t.id === "f-FALL") { values.FALL_ENABLED = t.checked; updateSaveButton(); }
    if (t.id === "f-TELEGRAM") {
      values.TELEGRAM_ENABLED = t.checked;
      for (const c of root.querySelectorAll("[data-tgtype]")) c.disabled = !t.checked;
      updateSaveButton();
    }
    if (t.dataset.tgtype) {
      const on = new Set(values.TELEGRAM_TYPES);
      if (t.checked) on.add(t.dataset.tgtype); else on.delete(t.dataset.tgtype);
      values.TELEGRAM_TYPES = TYPES.filter((x) => on.has(x));
      updateSaveButton();
    }
  });
  root.addEventListener("click", async (e) => {
    const mv = e.target.closest("[data-move]");
    if (mv) {
      const code = mv.dataset.move, dir = Number(mv.dataset.dir);
      const i = values.LANGS.indexOf(code), j = i + dir;
      if (i < 0 || j < 0 || j >= values.LANGS.length) return;
      [values.LANGS[i], values.LANGS[j]] = [values.LANGS[j], values.LANGS[i]];
      render();
      root.querySelector(`[data-move="${code}"][data-dir="${dir}"]:not([disabled])`)?.focus();
      updateSaveButton();
      return;
    }
    if (e.target.closest("#s-save")) {
      const errors = check();
      if (Object.keys(errors).length) { render(errors); updateSaveButton(); root.querySelector('[aria-invalid="true"]')?.focus(); return; }
      try {
        data = await api.put("/api/settings", { values });
        values = JSON.parse(JSON.stringify(data.values));
        render();
        toast({ title: "Settings saved", body: "They apply the next time main.py starts.", tone: "good" });
      } catch (err) {
        render(err.details && typeof err.details === "object" ? err.details : {});
        updateSaveButton();
        toast({ title: "Settings not saved", body: err.message, tone: "warning" });
      }
      return;
    }
    if (e.target.closest("#s-reset")) {
      if (!confirm("Reset all settings on this page to the defaults from config.py?")) return;
      try {
        data = await api.del("/api/settings");
        values = JSON.parse(JSON.stringify(data.values));
        render();
        toast({ title: "Defaults restored", body: "settings.json was removed.", tone: "info" });
      } catch (err) { toast({ title: "Could not reset", body: err.message, tone: "warning" }); }
      return;
    }
    if (e.target.closest("[data-retry]")) load();
  });

  const beforeUnload = (e) => { if (dirty()) { e.preventDefault(); e.returnValue = ""; } };
  window.addEventListener("beforeunload", beforeUnload);
  await load();
  return {
    canLeave: () => !dirty() || confirm("You have unsaved settings. Leave without saving?"),
    unmount() { alive = false; window.removeEventListener("beforeunload", beforeUnload); },
  };
}
