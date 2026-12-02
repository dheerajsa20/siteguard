// Rebuild: npm install pptxgenjs && node docs/poster/make_poster.js docs/poster/SiteGuard_Poster_A3.pptx
// SiteGuard A3 poster. Guidelines: headings Times New Roman 24 pt, text Times New Roman 20 pt.
const pptxgen = require("pptxgenjs");
const OUT = process.argv[2] || "SiteGuard_Poster_A3.pptx";

const FONT = "Times New Roman";
const H = 24, T = 20;                      // heading / text sizes (pt)
const INK = "1F2933", ACCENT = "B3471B", NAVY = "1E3A5F", CARD = "F4F6F8", LINE = "C9D1D9";

const pres = new pptxgen();
pres.defineLayout({ name: "A3_PORTRAIT", width: 11.69, height: 16.54 });
pres.layout = "A3_PORTRAIT";
pres.title = "SiteGuard poster";
pres.theme = { headFontFace: FONT, bodyFontFace: FONT };
const s = pres.addSlide();
s.background = { color: "FFFFFF" };

const L = 0.5, W = 11.69 - 2 * L;         // margins
const GAP = 0.18;
const COL = (W - GAP) / 2;

function text(str, x, y, w, h, opt = {}) {
  s.addText(str, Object.assign({ x, y, w, h, fontFace: FONT, fontSize: T, color: INK, margin: 0.06,
    valign: "top", isTextBox: true, paraSpaceAfter: 0 }, opt));
}
function card(x, y, w, h) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.08, fill: { color: CARD },
    line: { color: LINE, width: 1 } });
}
function heading(str, x, y, w) {
  text(str, x + 0.12, y + 0.08, w - 0.24, 0.45, { fontSize: H, bold: true, color: ACCENT });
}

// ------------------------------------------------------------------ header
let y = 0.3;
text("RV INSTITUTE OF TECHNOLOGY AND MANAGEMENT®", L, y, W, 0.45, { fontSize: H, bold: true, color: NAVY, align: "center" });
y += 0.45;
text("Approved by AICTE, Affiliated to VTU Belagavi  |  Department of ____________________", L, y, W, 0.38,
  { align: "center" });
y += 0.5;
text("SiteGuard: Real-Time AI Safety Monitoring for Construction Sites", L, y, W, 0.48,
  { fontSize: H, bold: true, color: ACCENT, align: "center" });
y += 0.55;
const team = ["Dheeraj", "Vedh", "Yashwanth", "Shashank", "Shantanu"];
const tcw = W / team.length;
team.forEach((n, i) => text([{ text: n + " ____", options: { bold: true, breakLine: true } },
                             { text: "USN __________" }], L + i * tcw, y, tcw, 0.72, { align: "center" }));
y += 0.74;
text([{ text: "Guide: ", options: { bold: true } },
      { text: "_______________ , Designation, Dept. of _______________ , RVITM, Bengaluru" }],
  L, y, W, 0.38, { align: "center" });
y += 0.46;

// ------------------------------------------------------------------ abstract | introduction
const abstract = "SiteGuard is an offline computer-vision system that watches construction-site CCTV in real " +
  "time. A fine-tuned YOLOv8 model detects workers, helmets and vests; BoT-SORT keeps worker IDs; MediaPipe " +
  "Pose detects falls; polygons mark danger zones. Violations trigger a siren, multilingual voice warnings, " +
  "photo logs and Telegram alerts. Helmets and vests reach 0.91 mAP50.";
const intro = "Construction is among the most hazardous occupations; many accidents involve missing helmets or " +
  "vests, unsafe areas, or falls. Safety officers cannot watch every worker, and CCTV is usually checked only " +
  "after an accident. SiteGuard turns existing cameras into an early-warning system that alerts workers and " +
  "supervisors immediately and runs fully offline on an ordinary laptop.";
const rowA = 3.72;
card(L, y, COL, rowA); heading("Abstract", L, y, COL);
text(abstract, L + 0.12, y + 0.55, COL - 0.24, rowA - 0.6, {});
card(L + COL + GAP, y, COL, rowA); heading("Introduction", L + COL + GAP, y, COL);
text(intro, L + COL + GAP + 0.12, y + 0.55, COL - 0.24, rowA - 0.6, {});
y += rowA + GAP;

// ------------------------------------------------------------------ methodology + block diagram
const rowB = 3.5;
card(L, y, W, rowB); heading("Methodology: system architecture", L, y, W);
const dy = y + 0.58, DH = 2.8;             // diagram area
const BOX = { fill: { color: "FFFFFF" }, line: { color: NAVY, width: 1.5 }, rectRadius: 0.07 };
function block(x, by, w, h, title, body, fill) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: by, w, h, rectRadius: 0.07, fill: { color: fill },
    line: { color: NAVY, width: 1.5 } });
  text([{ text: title, options: { bold: true, breakLine: true } }, { text: body }], x, by, w, h,
    { align: "center", valign: "middle", margin: 0.04 });
}
function arrow(x1, y1, x2, y2) {
  const o = { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1) || 0.001, h: Math.abs(y2 - y1) || 0.001,
    line: { color: "37474F", width: 2, endArrowType: "triangle" } };
  if (y2 < y1) o.flipV = true;
  s.addShape(pres.shapes.LINE, o);
}
const c1 = { x: L + 0.15, w: 1.45 }, c2 = { x: 2.45, w: 1.85 }, c3 = { x: 4.65, w: 2.0 },
      c4 = { x: 6.95, w: 1.85 }, c5 = { x: 8.95, w: 2.04 };
const mid = dy + DH / 2;
block(c1.x, mid - 0.7, c1.w, 1.4, "Input", "CCTV or video", "ECEFF1");
block(c2.x, mid - 1.0, c2.w, 2.0, "Detection", "YOLOv8 + BoT-SORT: workers + IDs", "E3F2FD");
const bh = 0.86, bg = (DH - 3 * bh) / 2;
const checks = [["PPE check", "helmet, vest", "E8F5E9"], ["Zone check", "feet in polygon", "FFF8E1"],
                ["Fall check", "MediaPipe Pose", "FFEBEE"]];
checks.forEach(([t, b, f], i) => block(c3.x, dy + i * (bh + bg), c3.w, bh, t, b, f));
block(c4.x, mid - 1.0, c4.w, 2.0, "Rule engine", "3 s voting + cooldown", "EDE7F6");
const ah = (DH - 0.2) / 2;
block(c5.x, dy, c5.w, ah, "Alerts", "siren, voice, photo, Telegram", "FFEBEE");
block(c5.x, dy + ah + 0.2, c5.w, ah, "Web console", "live view, incidents, reports", "E3F2FD");
arrow(c1.x + c1.w, mid, c2.x, mid);
checks.forEach((_, i) => {
  const cy = dy + i * (bh + bg) + bh / 2;
  arrow(c2.x + c2.w, mid, c3.x, cy);
  arrow(c3.x + c3.w, cy, c4.x, mid);
});
arrow(c4.x + c4.w, mid, c5.x, dy + ah / 2);
arrow(c4.x + c4.w, mid, c5.x, dy + ah + 0.2 + ah / 2);
y += rowB + GAP;

// ------------------------------------------------------------------ results | discussion
const rowC = 3.5;
card(L, y, W, rowC); heading("Results and Discussion", L, y, W);
const hdr = (t) => ({ text: t, options: { bold: true, fill: { color: NAVY }, color: "FFFFFF", align: "center" } });
const cell = (t, left) => ({ text: t, options: { align: left ? "left" : "center" } });
const rows = [[hdr("Class"), hdr("Precision"), hdr("Recall"), hdr("mAP50")],
  ...[["Hardhat", "0.97", "0.84", "0.91"], ["Safety Vest", "0.89", "0.89", "0.91"],
      ["NO-Safety Vest", "0.93", "0.76", "0.81"], ["Person", "0.79", "0.78", "0.86"],
      ["NO-Hardhat", "0.79", "0.56", "0.52"]].map(r => r.map((v, i) => cell(v, i === 0)))];
const tw = 5.45;
s.addTable(rows, { x: L + 0.12, y: y + 0.6, w: tw, colW: [2.0, 1.35, 1.0, 1.1], rowH: 0.38,
  fontFace: FONT, fontSize: T, color: INK, fill: { color: "FFFFFF" }, border: { type: "solid", pt: 1, color: LINE },
  margin: [0.02, 0.06, 0.02, 0.06], valign: "middle" });
text("Table 1: results on 74 unseen test images", L + 0.12, y + 0.6 + 6 * 0.38 + 0.06, tw, 0.4,
  { italic: true });
const bullets = [
  "Data: 2,599 train, 74 test images",
  "YOLOv8n, 100 epochs, 640 px",
  "Helmets and vests: 0.91 mAP50",
  "Bare heads weakest: 0.52 mAP50",
  "3 s voting stops one-frame alarms",
  "~8 frames/s on a 4-core CPU",
  "Next: retrain on site footage",
];
text(bullets.map((b, i) => ({ text: b, options: { bullet: true, breakLine: i < bullets.length - 1 } })),
  L + tw + 0.4, y + 0.58, W - tw - 0.55, rowC - 0.65, { paraSpaceAfter: 3 });
y += rowC + GAP;

// ------------------------------------------------------------------ references
const rowD = 16.54 - 0.3 - y;
card(L, y, W, rowD); heading("References", L, y, W);
text([
  { text: "[1] G. Jocher, A. Chaurasia, and J. Qiu, \"Ultralytics YOLOv8,\" version 8.0.0, 2023. [Online]. " +
          "Available: https://github.com/ultralytics/ultralytics", options: { breakLine: true } },
  { text: "[2] N. Aharon, R. Orfaig, and B.-Z. Bobrovsky, \"BoT-SORT: Robust Associations Multi-Pedestrian " +
          "Tracking,\" arXiv:2206.14651, 2022." },
], L + 0.12, y + 0.55, W - 0.24, rowD - 0.6, { paraSpaceAfter: 4 });

console.log("references card height", rowD.toFixed(2));
pres.writeFile({ fileName: OUT }).then(() => console.log("wrote", OUT));
