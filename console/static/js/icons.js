// SiteGuard icon set: drawn on a 24px grid with one stroke width (set in CSS: .icon).
// icon("helmet") returns an inline SVG string; decorative by default (aria-hidden).

const P = {
  // product icons
  helmet: '<path d="M3 17.5h18"/><path d="M5 17.5V15a7 7 0 0 1 14 0v2.5"/><path d="M9.5 8.6V6.8a2.5 2.5 0 0 1 5 0v1.8"/><path d="M3.5 17.5v1.5h17v-1.5"/>',
  vest: '<path d="M8.5 3.5 5 5.5v15h5.5V13h3v7.5H19v-15l-3.5-2-1.6 3.5h-3.8z"/><path d="M5 14h5.5M13.5 14H19"/>',
  zone: '<path d="M4 8.5 9 4l11 3-1.5 11.5L6 20z" stroke-dasharray="2.6 2.4"/><path d="M12 9.5v4"/><path d="M12 16.5v.01"/>',
  fall: '<circle cx="17.5" cy="5.5" r="2"/><path d="M15.5 8.5 9.5 12 5 11"/><path d="M9.5 12l1.5 4-3.5 3.5"/><path d="M13 10.5l3.5 3"/><path d="M3 21h18"/>',
  camera: '<path d="M3.5 7.5 15 4l2 6-11.5 3.5z"/><path d="M17 7.5l3.5-1v4l-3.5-.5"/><path d="M7.5 12.5 8.5 16H12"/><path d="M12 13v7H7"/>',
  check: '<path d="M5 12.5 9.5 17 19 7.5"/>',
  settings: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  shield: '<path d="M12 3 19 6v5.5c0 4.4-2.9 7.9-7 9.5-4.1-1.6-7-5.1-7-9.5V6z"/><path d="M8.8 12.2l2.2 2.2 4.2-4.4"/>',
  // navigation and actions
  overview: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="4.5" rx="1.5"/><rect x="13.5" y="11" width="7" height="9.5" rx="1.5"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/>',
  incidents: '<path d="M12 3.5 21 19H3z"/><path d="M12 10v4"/><path d="M12 16.8v.01"/>',
  report: '<path d="M6 3.5h8.5L19 8v12.5H6z"/><path d="M14 3.5V8h5"/><path d="M9 16.5v-3M12 16.5v-6M15 16.5v-2"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
  moon: '<path d="M19.5 14.5A7.5 7.5 0 0 1 9.5 4.5a7.5 7.5 0 1 0 10 10z"/>',
  volume: '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/>',
  mute: '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="m16 9.5 5 5M21 9.5l-5 5"/>',
  "chevron-left": '<path d="m14.5 6-6 6 6 6"/>',
  "chevron-right": '<path d="m9.5 6 6 6-6 6"/>',
  "chevron-down": '<path d="m6 9.5 6 6 6-6"/>',
  "arrow-up": '<path d="M12 19V5M6 11l6-6 6 6"/>',
  "arrow-down": '<path d="M12 5v14M6 13l6 6 6-6"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  expand: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  layers: '<path d="m12 4 8.5 4.5L12 13 3.5 8.5z"/><path d="m3.5 12.5 8.5 4.5 8.5-4.5"/><path d="m3.5 16.5 8.5 4.5 8.5-4.5"/>',
  download: '<path d="M12 4v11M7 10.5l5 5 5-5"/><path d="M4.5 19.5h15"/>',
  printer: '<path d="M7 9V3.5h10V9"/><rect x="3.5" y="9" width="17" height="7.5" rx="1.5"/><path d="M7 14h10v6.5H7z"/>',
  keyboard: '<rect x="2.5" y="6" width="19" height="12" rx="2"/><path d="M6 10h.01M9.5 10h.01M13 10h.01M16.5 10h.01M7.5 14h9"/>',
  "wifi-off": '<path d="M3 3l18 18"/><path d="M8.5 16.5a5 5 0 0 1 7 0"/><path d="M5 12.5a10 10 0 0 1 5-2.6M14.5 10a10 10 0 0 1 4.5 2.5"/><path d="M12 20h.01"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  worker: '<circle cx="12" cy="7.5" r="3.5"/><path d="M5 20.5a7 7 0 0 1 14 0"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5"/><path d="M12 7.8v.01"/>',
  alert: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V13"/><path d="M12 16.3v.01"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  trash: '<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/>',
  pencil: '<path d="M15.5 4.5l4 4L9 19H5v-4z"/><path d="m13.5 6.5 4 4"/>',
  undo: '<path d="M9 14.5 4 9.5l5-5"/><path d="M4 9.5h10.5a5.5 5.5 0 0 1 0 11H11"/>',
  refresh: '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 4.5v4.5H15"/>',
  calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
  filter: '<path d="M4 5.5h16l-6.2 7.5v5.5l-3.6 1.5V13z"/>',
};

export function icon(name, cls = "icon", label = "") {
  const body = P[name] || P.info;
  const a11y = label ? `role="img" aria-label="${label}"` : 'aria-hidden="true" focusable="false"';
  return `<svg class="${cls}" viewBox="0 0 24 24" ${a11y}>${body}</svg>`;
}

export const ICON_NAMES = Object.keys(P);

// The SiteGuard logo mark: an orange shield with a check, on a navy tile.
export function logoMark(cls = "brand-mark") {
  return `<svg class="${cls}" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
    <rect width="32" height="32" rx="8" fill="#13213A"/>
    <path d="M16 5.5 24.5 9v6.3c0 5.2-3.5 9.2-8.5 11.2-5-2-8.5-6-8.5-11.2V9z" fill="#EF8600"/>
    <path d="M12 15.8l2.8 2.8 5.4-5.6" fill="none" stroke="#13213A" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`;
}
