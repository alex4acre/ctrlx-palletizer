// SPDX-License-Identifier: MIT
// Palletizer UI: Editor (setup -> candidates -> layer view, playback, save, Data Layer paths) and Patterns (library).

"use strict";
// TOKEN, api(), banner(), $() and every() come from framework/ctrlx.js.

const NS = "http://www.w3.org/2000/svg";
const S = {
  options: null,
  inputs: null,          // inputs of the shown candidates (normalized by the backend)
  candidates: [],
  cand: null,            // the candidate in the layer view
  saved: null,           // "<id>/v<n>" when the layer view shows a saved version
  layer: 0,              // index into cand.layerList
  hover: null,           // place shown in the side panel
  play: null,            // running number of the current place during playback (null: off)
  timer: null,
  library: { patterns: [], active: "" },
  edit: null,            // the hand-built layout being edited (see "hand-built layouts" below), null: not editing
  drag: null,            // a case being dragged in the editor
};
window.S = S;            // for tests/ui/ui_check.py

// ---------------------------------------------------------------------------------------------------
// form <-> inputs

function setPath(obj, path, value) {
  const keys = path.split(".");
  let o = obj;
  keys.slice(0, -1).forEach((k) => { o = o[k] = o[k] || {}; });
  o[keys[keys.length - 1]] = value;
}
function getPath(obj, path) {
  return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);
}

function readForm() {
  const out = {};
  document.querySelectorAll("#setup [data-path]").forEach((el) => {
    if (el.type === "radio") {
      if (el.checked) setPath(out, el.dataset.path, el.value);
      return;
    }
    if (el.type === "number") {
      if (el.value === "") return;
      setPath(out, el.dataset.path, Number(el.value));
      return;
    }
    setPath(out, el.dataset.path, el.value);
  });
  if ($("layers-max").checked) out.stack.layers = "max";
  return out;
}

function fillForm(inputs) {
  document.querySelectorAll("#setup [data-path]").forEach((el) => {
    const v = getPath(inputs, el.dataset.path);
    if (v === undefined) return;
    if (el.type === "radio") el.checked = el.value === v;
    else if (el.dataset.path === "stack.layers") el.value = v === "max" ? "" : v;
    else el.value = v;
  });
  $("layers-max").checked = getPath(inputs, "stack.layers") === "max";
  formRules();
}

function formRules() {
  const custom = $("preset").value === "custom";
  $("pallet-length").disabled = !custom;
  $("pallet-width").disabled = !custom;
  if (!custom && S.options) {
    const p = S.options.presets[$("preset").value];
    $("pallet-length").value = p.length;
    $("pallet-width").value = p.width;
  }
  $("layers").disabled = $("layers-max").checked;
  const every = $("slip-where").value === "every";
  const anySlip = $("slip-where").value !== "none";
  document.querySelectorAll(".slip-opt").forEach((el, i) => { el.hidden = i === 0 ? !every : !anySlip; });
  const ref = $("ref-frame").value;
  document.querySelector(".ref-pcs").hidden = ref !== "pcs";
  document.querySelector(".ref-off").hidden = ref === "pallet";
  document.querySelector(".out-pcs").hidden = $("out-frame").value !== "pcs";
}

// ---------------------------------------------------------------------------------------------------
// generate + candidates

// The busy overlay: shown while a call to the core runs (after a short delay, so quick calls don't flash it).
let busyCount = 0;
let busyTimer = null;
async function busy(text, fn) {
  busyCount++;
  $("busy-text").textContent = text;
  if (busyCount === 1) busyTimer = setTimeout(() => { $("busy").hidden = false; }, 150);
  try {
    return await fn();
  } finally {
    busyCount--;
    if (busyCount === 0) {
      clearTimeout(busyTimer);
      $("busy").hidden = true;
    }
  }
}

// Inputs changed since the shown candidates were made: dim them until Generate is pressed.
function setStale(stale) {
  $("stale-hint").hidden = !stale;
  $("generate").classList.toggle("changed", stale);
  $("candidates").classList.toggle("stale", stale);
  $("layer-card").classList.toggle("stale", stale && !S.edit);
  $("save-card").classList.toggle("stale", stale && !S.edit);
}

async function generate() {
  if (!leaveEdit()) return;
  $("generate").disabled = true;
  try {
    const r = await busy("Generating patterns...", () => api("POST", "/generate", readForm()));
    banner("");
    setStale(false);
    S.inputs = r.inputs;
    S.candidates = r.candidates.map(expand);
    $("bound").textContent = `Upper bound (area): ${r.bound} per layer`;
    showCandidate(r.candidates[0], null);                // new inputs: show the best one
    renderCandidates();
  } catch (e) {
    banner(e.message);
  } finally {
    $("generate").disabled = false;
  }
}

// A compact candidate from /generate (layer types A/B once + the layers' heights) -> the full form with every place of
// every layer, as a saved version has it (app/generator.py compact_candidate()).
function expand(c) {
  if (c.layerList) return c;
  let n = 0;
  c.layerList = c.layerMeta.map((L) => ({
    ...L,
    places: c.layerTypes[L.type].map((t) => {
      n += 1;
      return { n, p: t.p, i: t.i, rect: t.rect, rot: t.rot, approach: t.approach, blocked: t.blocked,
        array: [t.xy[0], t.xy[1], L.zTop, t.xy[2], t.xy[3], t.xy[4], t.approach[2], L.index, t.p, n,
          L.slipSheet && t.p === 1 ? 1 : 0, 0, 0, 0] };
    }),
  }));
  return c;
}

function fmt(v, digits = 0, unit = "") {
  return v === null || v === undefined ? "–" : Number(v).toFixed(digits) + unit;
}

function renderCandidates() {
  const box = $("candidates");
  box.innerHTML = "";
  S.candidates.forEach((c, i) => {
    const el = document.createElement("button");
    el.className = "cand" + (S.cand && !S.saved && c.id === S.cand.id ? " sel" : "");
    el.id = "cand-" + i;
    el.title = "Show this candidate in the layer view below";
    const s = c.scores;
    const badges = [];
    if (s.optimal) badges.push('<span class="badge ok" title="As many cases per layer as the area allows: no pattern can hold more">optimal</span>');
    if (c.blocking) badges.push('<span class="badge err" title="The approach of at least one case crosses a case placed before it">blocked path</span>');
    else if (c.warnings.length) badges.push(`<span class="badge warn" title="${esc(c.warnings.join("\n"))}">${c.warnings.length} warning${c.warnings.length > 1 ? "s" : ""}</span>`);
    el.innerHTML = `<svg></svg>
      <div class="big">${c.perLayer} <small>per layer · ${c.total} total</small></div>
      <div class="name">${esc(c.name)}</div>
      <div class="scores">
        <span title="${HINT.area}">Area</span><span>${fmt(s.area, 0, " %")}</span>
        <span title="${HINT.stability}">Stability</span><span>${fmt(s.stability, 0, " %")}</span>
        <span title="${HINT.labels}">Labels out</span><span>${fmt(s.labelOut, 0, " %")}</span>
        <span title="${HINT.path}">Path/case</span><span>${fmt(s.pathPerCase, 2, " m")}</span>
      </div>
      <div>${badges.join("")}</div>`;
    drawLayer(el.querySelector("svg"), c, 0, { thumb: true });
    el.onclick = () => { if (leaveEdit()) { showCandidate(c, null); renderCandidates(); } };
    box.appendChild(el);
  });
}

const HINT = {
  area: "Share of the pallet area covered by the cases of the fullest layer",
  stability: "How well each layer rests on the one below: support of each case (capped at 100 %), counted fully if it rests on 2 or more cases, 60 % if on one; the weakest layer pair counts",
  labels: "Share of the outer cases whose label side faces outward",
  path: "Estimated robot path per case: pick point to approach point to place and back",
  lowest: "The smallest share of its base any case rests on; below Minimum support it is flagged",
};

function esc(t) {
  return String(t).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
}

// ---------------------------------------------------------------------------------------------------
// layer view

function showCandidate(c, saved) {
  stopPlay();
  S.cand = c;
  S.saved = saved;
  S.layer = Math.min(S.layer, c.layerList.length - 1);
  S.hover = null;
  $("layer-card").hidden = false;
  $("save-card").hidden = false;
  $("dl-card").hidden = false;
  $("cand-title").textContent = (saved ? saved + " · " : "") + c.name;
  $("saved-as").textContent = saved ? "Showing saved version " + saved : "";
  renderFacts(c);
  renderLayer();
  renderDataLayer();
}

const LAYER_B_TEXT = { none: "same as A", rotate180: "turned 180°", "mirror-x": "mirrored left-right",
  "mirror-y": "mirrored front-back", manual: "built by hand" };

function renderFacts(c) {
  const w = $("cand-warnings");
  w.innerHTML = c.warnings.map((t) => `<div class="warn-line" title="${/overlap|empty/.test(t) ? "Must be fixed before saving" : "A warning: the pattern can still be saved"}">${esc(t)}</div>`).join("");
  const s = c.scores;
  $("cand-facts").innerHTML = `
    <dt title="Cases per layer, layers and cases on the whole pallet">Cases</dt><dd>${c.perLayer !== null ? `${c.perLayer} per layer × ${c.layers} = ${c.total}` : `${c.total} in ${c.layers} layers`}</dd>
    <dt title="How the layers above the first are made">Layers</dt><dd>${LAYER_B_TEXT[c.layerB] || c.layerB}</dd>
    <dt title="Height of the load: cases plus slip sheets">Stack height</dt><dd>${fmt(c.view.height, 0, " mm")}</dd>
    <dt title="${HINT.area}">Area used</dt><dd>${fmt(s.area, 1, " %")}</dd>
    <dt title="${HINT.stability}. Lowest support: ${HINT.lowest}">Stability</dt><dd>${fmt(s.stability, 0, " %")}${s.minSupport !== null ? ` (lowest support ${fmt(s.minSupport, 0, " %")})` : ""}</dd>
    <dt title="${HINT.labels}">Labels out</dt><dd>${fmt(s.labelOut, 0, " %")}</dd>
    <dt title="${HINT.path}">Path per case</dt><dd>${fmt(s.pathPerCase, 2, " m")}</dd>`;
  $("edit-start").hidden = !!S.edit;
}

function renderLayer() {
  const c = S.cand;
  if (!c) return;
  const count = S.edit ? S.edit.layers.length : c.layerList.length;
  S.layer = Math.min(S.layer, count - 1);
  const L = c.layerList[Math.min(S.layer, c.layerList.length - 1)];
  const layout = S.edit ? S.edit.layers : c.layout && c.layout.layers;
  const kind = layout ? sourceText(layout[S.layer]) : L.type;
  const stab = L.stability !== undefined && L.stability !== null ? ` · stability ${fmt(L.stability, 0, " %")}` : "";
  $("layer-label").textContent = `Layer ${S.layer + 1} / ${count} · ${kind} · top ${fmt(L.zTop, 0)} mm${stab}${L.slipSheet ? " · slip sheet" : ""}`;
  $("layer-prev").disabled = S.layer === 0;
  $("layer-next").disabled = S.layer === count - 1;
  if (S.edit && !S.play) {
    drawEdit($("layer-svg"));
    renderEditBar();
  } else {
    drawLayer($("layer-svg"), c, S.layer, { play: S.play, hover: S.hover });
  }
  renderPlace();
  $("play-pos").textContent = S.play ? `case ${S.play} of ${c.total}` : "";
}

function el(tag, attrs, parent) {
  const e = document.createElementNS(NS, tag);
  Object.entries(attrs || {}).forEach(([k, v]) => e.setAttribute(k, v));
  if (parent) parent.appendChild(e);
  return e;
}

// Pallet axes as seen in the view: the corner's position and the directions of X and Y (view x right, y away).
const AXES = {
  "front-left": { o: [0, 0], x: [1, 0], y: [0, 1] },
  "front-right": { o: [1, 0], x: [0, 1], y: [-1, 0] },
  "back-right": { o: [1, 1], x: [-1, 0], y: [0, -1] },
  "back-left": { o: [0, 1], x: [0, -1], y: [1, 0] },
};

const R = (x0, y0, w, h, cls, p) => el("rect", { x: x0, y: -(y0 + h), width: w, height: h, class: cls }, p);

// The pallet and the overhang limit; returns the margin around it (in mm).
function drawFrame(svg, v, thumb) {
  const F = v.front, D = v.depth;
  const m = Math.max(F, D) * (thumb ? 0.04 : 0.13);
  const xmin = Math.min(0, -v.overhangFront) - m, xmax = Math.max(F, F + v.overhangFront) + m;
  const ymin = Math.min(0, -v.overhangDepth) - m * (thumb ? 1 : 1.6), ymax = Math.max(D, D + v.overhangDepth) + m * (thumb ? 1 : 0.35);
  svg.innerHTML = "";
  svg.setAttribute("viewBox", `${xmin} ${-ymax} ${xmax - xmin} ${ymax - ymin}`);
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
  R(0, 0, F, D, "pallet", svg);
  if (v.overhangFront || v.overhangDepth) {
    R(-v.overhangFront, -v.overhangDepth, F + 2 * v.overhangFront, D + 2 * v.overhangDepth, "limit", svg);
  }
  return m;
}

// The robot side and the pallet axes.
function drawMarks(svg, v, m) {
  const F = v.front, D = v.depth;
  const rt = el("text", { x: F / 2, y: -(Math.min(0, -v.overhangDepth) - m * 0.9), class: "robot", "font-size": m * 0.35 }, svg);
  rt.textContent = "▼ robot side (front) ▼";
  const ax = AXES[v.origin];
  const ox = ax.o[0] * F, oy = ax.o[1] * D, len = Math.min(F, D) * 0.22, fsz = m * 0.32;
  [["x", ax.x, "ax-x", "X"], ["y", ax.y, "ax-y", "Y"]].forEach(([, d, cls, txt]) => {
    el("line", { x1: ox, y1: -oy, x2: ox + d[0] * len, y2: -(oy + d[1] * len), class: cls }, svg);
    const t = el("text", { x: ox + d[0] * (len + fsz * 0.9), y: -(oy + d[1] * (len + fsz * 0.9)), class: "ax-t-" + txt.toLowerCase(),
      "font-size": fsz, "text-anchor": "middle", "dominant-baseline": "central" }, svg);
    t.textContent = txt;
  });
  el("circle", { cx: ox, cy: -oy, r: fsz * 0.18, class: "appr-head" }, svg);
}

function drawLabelSides(svg, x0, y0, w, h, rot, face) {
  // the label faces: parallel to the case length (length-side) or to its width
  const alongX = (rot === 0) === (face === "length-side");
  const inset = Math.min(w, h) * 0.08;
  if (alongX) {
    el("line", { x1: x0 + inset, x2: x0 + w - inset, y1: -(y0 + inset), y2: -(y0 + inset), class: "labelside" }, svg);
    el("line", { x1: x0 + inset, x2: x0 + w - inset, y1: -(y0 + h - inset), y2: -(y0 + h - inset), class: "labelside" }, svg);
  } else {
    el("line", { x1: x0 + inset, x2: x0 + inset, y1: -(y0 + inset), y2: -(y0 + h - inset), class: "labelside" }, svg);
    el("line", { x1: x0 + w - inset, x2: x0 + w - inset, y1: -(y0 + inset), y2: -(y0 + h - inset), class: "labelside" }, svg);
  }
}

function drawLayer(svg, c, li, opts) {
  const v = c.view;
  const thumb = !!opts.thumb;
  const m = drawFrame(svg, v, thumb);
  if (!c.layerList[li]) return;
  const L = c.layerList[li];
  if (!thumb && li > 0) {
    c.layerList[li - 1].places.forEach((p) => R(p.rect[0], p.rect[1], p.rect[2], p.rect[3], "below", svg));
  }
  const fs = Math.min(...L.places.map((p) => Math.min(p.rect[2], p.rect[3])), 1e9) * 0.32;
  const face = S.inputs ? S.inputs.case.labelFace : "none";
  L.places.forEach((p) => {
    const [x0, y0, w, h] = p.rect;
    let state = "";
    if (opts.play) state = p.n < opts.play ? "done" : p.n === opts.play ? "cur" : "todo";
    const r = R(x0, y0, w, h, `case ${state}${p.blocked ? " blocked" : ""}${opts.hover && opts.hover.n === p.n ? " hover" : ""}`, svg);
    if (!thumb) {
      r.addEventListener("mouseenter", () => { S.hover = p; renderPlace(); r.classList.add("hover"); drawApproach(svg, p); });
      r.addEventListener("mouseleave", () => { r.classList.remove("hover"); });
      r.dataset.n = p.n;
    }
    if (face !== "none" && state !== "todo") drawLabelSides(svg, x0, y0, w, h, p.rot, face);
    if (!thumb) {
      const t = el("text", { x: x0 + w / 2, y: -(y0 + h / 2), class: "num " + state, "font-size": fs }, svg);
      t.textContent = p.p;
    }
  });
  if (thumb) return;
  drawMarks(svg, v, m);
  const cur = opts.play ? L.places.find((p) => p.n === opts.play) : opts.hover && L.places.find((p) => p.n === opts.hover.n);
  if (cur) drawApproach(svg, cur);
}

function drawApproach(svg, p) {
  svg.querySelectorAll(".appr, .appr-head.a").forEach((e) => e.remove());
  const [x0, y0, w, h] = p.rect;
  const cx = x0 + w / 2, cy = y0 + h / 2;
  const [dx, dy] = p.approach;
  const n = Math.hypot(dx, dy);
  if (!n) return;
  const len = Math.min(w, h) * 0.45;
  const ux = dx / n, uy = dy / n;
  const sx = cx + ux * len * 1.6, sy = cy + uy * len * 1.6;   // from outside the case towards its centre
  const ex = cx + ux * len * 0.35, ey = cy + uy * len * 0.35;
  el("line", { x1: sx, y1: -sy, x2: ex, y2: -ey, class: "appr" }, svg);
  const hs = len * 0.25, px = -uy, py = ux;
  el("polygon", { points: `${ex},${-ey} ${ex + ux * hs + px * hs * 0.6},${-(ey + uy * hs + py * hs * 0.6)} ${ex + ux * hs - px * hs * 0.6},${-(ey + uy * hs - py * hs * 0.6)}`,
    class: "appr-head a" }, svg);
}

function renderPlace() {
  const p = S.play ? findPlace(S.play) : S.hover;
  const box = $("place-info");
  if (!p) {
    box.innerHTML = '<dt class="hint">Point at a case</dt><dd></dd>';
    return;
  }
  const a = p.array;
  box.innerHTML = `
    <dt>Case</dt><dd>#${p.n} · layer ${a[7]} · place ${p.p}</dd>
    <dt>X Y Z</dt><dd>${fmt(a[0], 1)} · ${fmt(a[1], 1)} · ${fmt(a[2], 1)} mm</dd>
    <dt>C</dt><dd>${fmt(a[3], 0)}°</dd>
    <dt>Approach</dt><dd>${fmt(a[4], 0)} · ${fmt(a[5], 0)} · ${fmt(a[6], 0)} mm</dd>
    <dt>Slip sheet</dt><dd>${a[10] ? "put one down first" : "–"}</dd>
    ${p.blocked ? '<dt>Path</dt><dd class="badge err">crosses a placed case</dd>' : ""}
    <dt>Node</dt><dd><code>${esc(nodePath("layer/" + a[7] + "/place/" + p.p))}</code></dd>`;
  renderDataLayer(p);
}

function findPlace(n) {
  for (const L of S.cand.layerList) {
    const p = L.places.find((q) => q.n === n);
    if (p) return p;
  }
  return null;
}

// ---------------------------------------------------------------------------------------------------
// playback

function stopPlay() {
  clearTimeout(S.timer);
  S.timer = null;
  $("play").textContent = "▶ Play order";
}

function stepPlay() {
  const c = S.cand;
  if (!c) return false;
  S.play = S.play ? S.play + 1 : 1;
  if (S.play > c.total) {
    S.play = null;
    renderLayer();
    return false;
  }
  const p = findPlace(S.play);
  S.layer = p.array[7] - 1;
  renderLayer();
  return true;
}

function tick() {
  if (stepPlay()) S.timer = setTimeout(tick, Number($("play-speed").value));
  else stopPlay();
}

$("play").onclick = () => {
  if (S.timer) { stopPlay(); return; }
  $("play").textContent = "⏸ Pause";
  if (!S.play) S.layer = 0;
  tick();
};
$("play-step").onclick = () => { stopPlay(); stepPlay(); };
$("play-reset").onclick = () => { stopPlay(); S.play = null; S.layer = 0; renderLayer(); };
function layerCount() { return S.edit ? S.edit.layers.length : S.cand ? S.cand.layerList.length : 0; }
function goLayer(d) {
  const n = S.layer + d;
  if (n < 0 || n >= layerCount()) return;
  S.layer = n;
  S.hover = null;
  if (S.edit) { S.edit.sel = null; S.edit.ordering = false; S.edit.orderTmp = []; }
  renderLayer();
}
$("layer-prev").onclick = () => goLayer(-1);
$("layer-next").onclick = () => goLayer(1);

// ---------------------------------------------------------------------------------------------------
// save + Data Layer

function slug(t) {
  return (t || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^[^a-z]+/, "").replace(/-+$/, "").slice(0, 40) || "";
}

function nodePath(rest) {
  const base = S.saved ? `palletizer/patterns/${S.saved}` : `palletizer/patterns/${$("save-id").value || "<id>"}/<version>`;
  return rest ? `${base}/${rest}` : base;
}

function renderDataLayer(place) {
  if (!S.cand) return;
  const p = place || S.hover;
  const rows = [
    ["Active pattern", "palletizer/active/pattern"],
    ["Layers", nodePath("layer-count")],
    ["Cases on the pallet", nodePath("place-count")],
    ["Case by layer + place", nodePath(p ? `layer/${p.array[7]}/place/${p.p}` : "layer/<l>/place/<p>")],
    ["Case by running number", nodePath(p ? `place/${p.n}` : "place/<n>")],
  ];
  $("dl-paths").innerHTML = rows.map(([k, path], i) =>
    `<tr><td>${k}</td><td><code>${esc(path)}</code></td><td><button data-copy="${i}" title="Copy this path to the clipboard">Copy</button></td></tr>`).join("");
  $("dl-paths").querySelectorAll("button").forEach((b) => {
    b.onclick = () => copy(rows[Number(b.dataset.copy)][1]);
  });
  const active = S.library.active;
  $("dl-state").textContent = !S.saved ? "Not on the Data Layer yet: save it first"
    : S.saved === active ? "Published · active" : "Published · not active";
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    banner("Copied: " + text, true);
  } catch (e) {
    const t = document.createElement("textarea");
    t.value = text;
    document.body.appendChild(t);
    t.select();
    try { document.execCommand("copy"); banner("Copied: " + text, true); } catch (e2) { banner("Copy failed"); }
    t.remove();
  }
}

$("save-name").oninput = () => {
  if (!$("save-id").dataset.touched) $("save-id").value = slug($("save-name").value);
  renderDataLayer();
};
$("save-id").oninput = () => { $("save-id").dataset.touched = "1"; renderDataLayer(); };

async function save(activate) {
  if (!S.cand || !S.inputs) return;
  const id = $("save-id").value.trim() || slug($("save-name").value);
  if (!id) { banner("Give the pattern a name or an id"); return; }
  try {
    if (S.edit) await flushEval();
    const body = { name: $("save-name").value.trim() || id, inputs: S.inputs, activate };
    if (S.edit) body.layout = { layers: S.edit.layers };
    else if (S.cand.layout) body.layout = S.cand.layout;
    else body.candidate = S.cand.id;
    const r = await busy("Saving...", () => api("POST", "/patterns/" + encodeURIComponent(id), body));
    if (S.edit) stopEdit();
    banner(`Saved ${r.saved}` + (activate ? " and activated" : ""), true);
    await refreshLibrary();
    const doc = await api("GET", "/patterns/" + r.saved);
    if (doc.layout) doc.candidate.layout = doc.layout;
    showCandidate(doc.candidate, r.saved);
    renderCandidates();
  } catch (e) {
    banner(e.message);
  }
}
$("save").onclick = () => save(false);
$("save-activate").onclick = () => save(true);

// ---------------------------------------------------------------------------------------------------
// patterns page

async function refreshLibrary() {
  S.library = await api("GET", "/patterns");
  renderLibrary();
  renderActive();
}

function renderActive() {
  const a = S.library.active;
  $("active-chip").textContent = a ? "Active: " + a : "No active pattern";
  $("active-chip").className = "chip" + (a ? " ok" : "");
}

function renderLibrary() {
  const body = document.querySelector("#pattern-table tbody");
  body.innerHTML = "";
  $("no-patterns").hidden = S.library.patterns.length > 0;
  S.library.patterns.forEach((pat) => {
    pat.versions.slice().reverse().forEach((v, i) => {
      const ref = `${pat.id}/${v.version}`;
      const isActive = ref === S.library.active;
      const tr = document.createElement("tr");
      if (i === 0) tr.className = "first";
      tr.innerHTML = `
        <td>${i === 0 ? `<b>${esc(pat.name)}</b><br><code>${esc(pat.id)}</code>` : ""}</td>
        <td>${v.version} ${isActive ? '<span class="badge ok">active</span>' : ""}</td>
        <td>${esc(v.saved.replace("T", " "))}</td>
        <td>${v.perLayer !== null ? `${v.perLayer} × ${v.layers} = ${v.total}` : `${v.total} in ${v.layers} layers`}${v.kind === "manual" ? " · by hand" : ""}</td>
        <td>${v.pallet.length} × ${v.pallet.width} / ${v.case.length} × ${v.case.width} × ${v.case.height}</td>
        <td class="actions">
          <button data-a="open" title="Show this version in the Editor (and edit it by hand from there)">Open</button>
          <button data-a="activate" ${isActive ? "disabled" : ""} title="Make this version the active pattern (palletizer/active/pattern)">Activate</button>
          <button data-a="json" title="Download this version as JSON (can be imported again)">JSON</button>
          <button data-a="csv" title="Download the place positions as a CSV table">CSV</button>
          <button data-a="delete" ${isActive ? "disabled title='The active version cannot be deleted: activate another version first'" : "title='Delete this version (asks first)'"}>Delete</button>
        </td>`;
      tr.querySelectorAll("button").forEach((b) => { b.onclick = () => patternAction(b.dataset.a, pat, v.version); });
      body.appendChild(tr);
    });
  });
}

async function patternAction(action, pat, ver) {
  const ref = `${pat.id}/${ver}`;
  try {
    if (action === "open") {
      if (!leaveEdit()) return;
      const doc = await busy("Loading...", () => api("GET", "/patterns/" + ref));
      if (doc.layout) doc.candidate.layout = doc.layout;
      S.inputs = doc.inputs;
      setStale(false);
      fillForm(doc.inputs);
      $("save-name").value = doc.name;
      $("save-id").value = doc.id;
      $("save-id").dataset.touched = "1";
      S.candidates = [];
      $("candidates").innerHTML = '<p class="hint">Showing a saved version. Change the setup or Generate to see candidates.</p>';
      $("bound").textContent = "";
      S.layer = 0;
      showCandidate(doc.candidate, ref);
      showView("editor");
    } else if (action === "activate") {
      await api("POST", `/patterns/${ref}/activate`);
      banner(`${ref} is the active pattern`, true);
      await refreshLibrary();
      renderDataLayer();
    } else if (action === "json" || action === "csv") {
      const r = await api("GET", `/patterns/${ref}/export?format=${action}`, undefined, { raw: true });
      const blob = await r.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${pat.id}-${ver}.${action}`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    } else if (action === "delete") {
      if (!confirm(`Delete ${ref}? A pallet in progress may still be using it.`)) return;
      await api("DELETE", "/patterns/" + ref);
      banner(`Deleted ${ref}`, true);
      await refreshLibrary();
    }
  } catch (e) {
    banner(e.message);
  }
}

$("import-file").onchange = async () => {
  const f = $("import-file").files[0];
  if (!f) return;
  try {
    const doc = JSON.parse(await f.text());
    const r = await busy("Importing...", () => api("POST", "/import", doc));
    banner("Imported as " + r.saved, true);
    await refreshLibrary();
  } catch (e) {
    banner(e.message);
  }
  $("import-file").value = "";
};

// ---------------------------------------------------------------------------------------------------
// hand-built layouts
//
// S.edit.layers is the layout (app/generator.py evaluate()), from the bottom up, in view coordinates:
//   {source: "own", boxes: [[x0, y0, rot], ...], order: [box index, ...] | null}
//   {source: "copy" | "rotate180" | "mirror-x" | "mirror-y", of: <earlier layer, 1-based>}
// Every change is checked by the core (POST /evaluate, quick): places, approach, stability and warnings come back as
// a candidate in S.cand, so playback, the side panel and saving work as for a generated one.

const SOURCE_TEXT = { own: "own layout", copy: "copy of layer", rotate180: "turned 180° from layer",
  "mirror-x": "mirrored left-right from layer", "mirror-y": "mirrored front-back from layer" };

function sourceText(L) {
  if (!L) return "";
  return L.source === "own" ? SOURCE_TEXT.own : `${SOURCE_TEXT[L.source]} ${L.of}`;
}

function store(key, value) {
  try {
    if (value === undefined) return localStorage.getItem("palletizer." + key);
    localStorage.setItem("palletizer." + key, value);
  } catch (e) { /* a convenience only */ }
  return null;
}

function geom() {
  const v = S.cand.view, f = S.inputs.fit, cs = S.inputs.case;
  return { F: v.front, D: v.depth, ohF: v.overhangFront, ohD: v.overhangDepth, g: f.gap, cl: cs.length, cw: cs.width };
}

function dims(rot) {
  const G = geom();
  return rot === 0 ? [G.cl, G.cw] : [G.cw, G.cl];
}

// The cases of layer n (0-based) as {x0, y0, w, h, rot}.
function resolveLayer(n) {
  const L = S.edit.layers[n];
  if (L.source === "own") {
    return L.boxes.map(([x0, y0, rot]) => { const [w, h] = dims(rot); return { x0, y0, w, h, rot }; });
  }
  const src = resolveLayer(L.of - 1);
  if (L.source === "copy") return src;
  const G = geom();
  return src.map((b) => ({
    ...b,
    x0: L.source === "rotate180" || L.source === "mirror-x" ? G.F - b.x0 - b.w : b.x0,
    y0: L.source === "rotate180" || L.source === "mirror-y" ? G.D - b.y0 - b.h : b.y0,
  }));
}

const overlap = (a, b) => {
  const ox = Math.min(a.x0 + a.w, b.x0 + b.w) - Math.max(a.x0, b.x0);
  const oy = Math.min(a.y0 + a.h, b.y0 + b.h) - Math.max(a.y0, b.y0);
  return ox > 0 && oy > 0 ? ox * oy : 0;
};

function outside(b) {
  const G = geom(), e = 0.5;
  return b.x0 < -G.ohF - e || b.x0 + b.w > G.F + G.ohF + e || b.y0 < -G.ohD - e || b.y0 + b.h > G.D + G.ohD + e;
}

function badSet(boxes) {
  const bad = new Set();
  boxes.forEach((b, i) => {
    if (outside(b)) bad.add(i);
    for (let j = i + 1; j < boxes.length; j++) {
      if (overlap(b, boxes[j]) > 1) { bad.add(i); bad.add(j); }
    }
  });
  return bad;
}

// A candidate's layers -> a layout: the first layer of each type is its own layout (layer B turned or mirrored
// from layer A, as generated), the others copies.
function layoutFromCandidate(c) {
  if (c.layout) return JSON.parse(JSON.stringify(c.layout.layers));
  const first = {};
  return c.layerList.map((L, k) => {
    if (first[L.type] !== undefined) return { source: "copy", of: first[L.type] };
    first[L.type] = k + 1;
    if (k > 0 && L.type === "B" && ["rotate180", "mirror-x", "mirror-y"].includes(c.layerB) && first.A) {
      return { source: c.layerB, of: first.A };
    }
    return { source: "own", boxes: L.places.slice().sort((a, b) => (a.i ?? 0) - (b.i ?? 0)).map((p) => [p.rect[0], p.rect[1], p.rot]), order: null };
  });
}

function blankLayout() {
  const n = Number($("layers").value) || 1;
  const layers = [{ source: "own", boxes: [], order: null }];
  for (let k = 2; k <= Math.min(n, 100); k++) layers.push({ source: "copy", of: 1 });
  return layers;
}

async function startEdit(layers) {
  stopPlay();
  S.play = null;
  S.edit = { layers, sel: null, ordering: false, orderTmp: [], dirty: false, seq: 1, evalSeq: 0, issues: null,
    snap: store("snap") || "edges+grid", step: Number(store("step")) || 10, pending: null };
  S.saved = null;
  S.hover = null;
  $("edit-bar").hidden = false;
  $("layer-svg").classList.add("editing");
  $("layer-card").classList.remove("stale");
  $("save-card").classList.remove("stale");
  $("ed-snap").value = S.edit.snap;
  $("ed-step").value = S.edit.step;
  await runEval();
  if (!S.edit) return;
  if (!S.cand || S.edit.evalSeq !== S.edit.seq) { stopEdit(); return; }
  $("layer-card").hidden = false;
  $("save-card").hidden = false;
  $("dl-card").hidden = false;
  $("cand-title").textContent = "Built by hand";
  $("saved-as").textContent = "";
  renderFacts(S.cand);
  renderCandidates();
  renderLayer();
  renderDataLayer();
}

function stopEdit() {
  S.edit = null;
  S.drag = null;
  $("edit-bar").hidden = true;
  $("layer-svg").classList.remove("editing");
  $("edit-start").hidden = !S.cand;
}

// Leaving the editor (Generate, another candidate, opening a pattern): asks first if the layout was changed.
function leaveEdit() {
  if (!S.edit) return true;
  if (S.edit.dirty && !confirm("Leave the hand-built layout? Changes that are not saved are lost.")) return false;
  stopEdit();
  return true;
}

let evalTimer = null;

function changedLayout(renderNow = true) {
  S.edit.dirty = true;
  scheduleEval();
  if (renderNow) renderLayer();
}

function scheduleEval() {
  if (!S.edit) return;
  S.edit.seq += 1;
  $("ed-status").textContent = "Checking...";
  clearTimeout(evalTimer);
  evalTimer = setTimeout(() => { evalTimer = null; runEval(); }, 120);
}

async function runEval() {
  const E = S.edit;
  const seq = E.seq;
  const run = (async () => {
    try {
      const r = await api("POST", "/evaluate", { inputs: readForm(), layout: { layers: E.layers } });
      if (S.edit !== E || seq !== E.seq) return;
      S.inputs = r.inputs;
      const c = expand(r.candidate);
      c.layout = r.layout;
      S.cand = c;
      E.issues = r.issues;
      E.evalSeq = seq;
      $("ed-status").textContent = "";
      banner("");
      renderFacts(c);
      renderLayer();
      renderDataLayer();
    } catch (e) {
      if (S.edit === E && seq === E.seq) $("ed-status").textContent = "";
      banner(e.message);
    }
  })();
  E.pending = run;
  return run;
}

async function flushEval() {
  if (!S.edit) return;
  if (evalTimer) { clearTimeout(evalTimer); evalTimer = null; await runEval(); }
  if (S.edit && S.edit.pending) await S.edit.pending;
}

function curLayer() { return S.edit.layers[S.layer]; }

function renderEditBar() {
  const E = S.edit, L = curLayer(), own = L.source === "own";
  const G = geom();
  [0, 90].forEach((rot) => {
    const svg = document.querySelector(`#tray-${rot} svg`);
    const [w, h] = dims(rot), sc = 30 / Math.max(G.cl, G.cw);
    svg.setAttribute("viewBox", "-22 -17 44 34");
    svg.innerHTML = `<rect x="${-w * sc / 2}" y="${-h * sc / 2}" width="${w * sc}" height="${h * sc}"></rect>`;
  });
  const src = $("ed-source");
  src.value = L.source;
  src.disabled = S.layer === 0;
  const of = $("ed-of");
  of.innerHTML = Array.from({ length: S.layer }, (_, k) => `<option value="${k + 1}">${k + 1}</option>`).join("");
  of.hidden = own;
  if (!own) of.value = String(L.of);
  document.querySelectorAll(".tray").forEach((b) => { b.disabled = !own || E.ordering; });
  $("ed-turn").disabled = $("ed-remove").disabled = !own || E.sel === null || E.ordering;
  $("ed-clear").disabled = !own || !L.boxes.length || E.ordering;
  $("ed-del").disabled = E.layers.length === 1 || E.ordering;
  $("ed-add").disabled = $("ed-fill").disabled = E.layers.length >= 100 || E.ordering;
  $("ed-order").disabled = !own || !L.boxes.length;
  $("ed-auto").disabled = !own || (!L.order && !E.ordering);
  $("ed-order").textContent = E.ordering ? `Finish order (${E.orderTmp.length} of ${L.boxes.length})` : "Set order";
  $("ed-order").classList.toggle("primary", E.ordering);
  $("ed-step-l").hidden = E.snap === "edges" || E.snap === "off";
  let note = "";
  if (E.ordering) note = "Click the cases in the order they are placed. Cases you don't click follow in the automatic order.";
  else if (L.source === "copy") note = `Same cases and order as layer ${L.of}: edit layer ${L.of}, or choose "Own layout" to change this layer alone.`;
  else if (!own) note = `Follows layer ${L.of}; placed in the automatic order. Choose "Own layout" to change this layer alone.`;
  else if (!L.boxes.length) note = "Drag a case symbol from the top left onto the pallet. Click a case to select it; then turn it (R), remove it (Delete) or nudge it (arrow keys; Shift: 1 mm).";
  else if (L.order) note = `Place order set by hand for the first ${L.order.length} case(s). Adding or removing a case returns it to the automatic order.`;
  $("ed-note").textContent = note;
}

function drawEdit(svg) {
  const E = S.edit, c = S.cand, v = c.view;
  const m = drawFrame(svg, v, false);
  const L = curLayer(), own = L.source === "own";
  if (S.layer > 0) resolveLayer(S.layer - 1).forEach((b) => R(b.x0, b.y0, b.w, b.h, "below", svg));
  const boxes = resolveLayer(S.layer);
  const bad = badSet(boxes);
  const fresh = E.evalSeq === E.seq && c.layerList[S.layer];
  const byI = {};
  if (fresh) c.layerList[S.layer].places.forEach((p) => { byI[p.i] = p; });
  const fs = Math.min(...boxes.map((b) => Math.min(b.w, b.h)), 1e9) * 0.32;
  const face = S.inputs.case.labelFace;
  boxes.forEach((b, k) => {
    const pos = E.ordering ? E.orderTmp.indexOf(k) : -1;
    let cls = "case" + (own ? " grab" : " derived") + (bad.has(k) ? " bad" : "") + (own && E.sel === k ? " sel" : "");
    if (E.ordering && pos < 0) cls += " unordered";
    const r = R(b.x0, b.y0, b.w, b.h, cls, svg);
    r.dataset.i = k;
    el("title", {}, r).textContent = E.ordering ? "Click to place this case next"
      : own ? (bad.has(k) ? "Overlaps another case or is outside the allowed area. " : "") + "Drag to move; click to select"
        : "Part of a layer made from layer " + L.of + ": change that layer, or choose Own layout";
    r.addEventListener("mouseenter", () => {
      if (S.drag || !byI[k]) return;
      S.hover = byI[k];
      renderPlace();
      drawApproach(svg, byI[k]);
    });
    if (face !== "none") drawLabelSides(svg, b.x0, b.y0, b.w, b.h, b.rot, face);
    const t = el("text", { x: b.x0 + b.w / 2, y: -(b.y0 + b.h / 2), class: "num" + (E.ordering && pos < 0 ? " todo" : ""), "font-size": fs }, svg);
    t.dataset.t = k;
    t.textContent = E.ordering ? (pos >= 0 ? pos + 1 : "") : byI[k] ? byI[k].p : "";
  });
  drawMarks(svg, v, m);
}

function svgPoint(ev) {
  const svg = $("layer-svg");
  const pt = svg.createSVGPoint();
  pt.x = ev.clientX;
  pt.y = ev.clientY;
  const p = pt.matrixTransform(svg.getScreenCTM().inverse());
  return { x: p.x, y: -p.y };
}

function insideSvg(ev) {
  const r = $("layer-svg").getBoundingClientRect();
  return ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom;
}

// Snaps a case at x0, y0 (size w x h; k = its index, -1 for a new one) -> {x, y, gx, gy} (gx, gy: guide lines).
function snapPos(k, x0, y0, w, h) {
  const E = S.edit, G = geom(), mode = E.snap;
  const ctm = $("layer-svg").getScreenCTM();
  const tol = 10 / (ctm ? ctm.a : 1);
  let x = x0, y = y0, gx = null, gy = null;
  if (mode === "edges" || mode === "edges+grid") {
    const xs = [[0, 0], [G.F - w, G.F], [-G.ohF, -G.ohF], [G.F + G.ohF - w, G.F + G.ohF]];
    const ys = [[0, 0], [G.D - h, G.D], [-G.ohD, -G.ohD], [G.D + G.ohD - h, G.D + G.ohD]];
    resolveLayer(S.layer).forEach((o, j) => {
      if (j === k) return;
      const ox1 = o.x0 + o.w, oy1 = o.y0 + o.h;
      xs.push([ox1 + G.g, ox1], [o.x0 - G.g - w, o.x0], [o.x0, o.x0], [ox1 - w, ox1]);
      ys.push([oy1 + G.g, oy1], [o.y0 - G.g - h, o.y0], [o.y0, o.y0], [oy1 - h, oy1]);
    });
    if (S.layer > 0) {
      resolveLayer(S.layer - 1).forEach((o) => {
        xs.push([o.x0, o.x0], [o.x0 + o.w - w, o.x0 + o.w]);
        ys.push([o.y0, o.y0], [o.y0 + o.h - h, o.y0 + o.h]);
      });
    }
    const best = (list, v) => list.reduce((b, c) => (Math.abs(c[0] - v) < tol && (!b || Math.abs(c[0] - v) < Math.abs(b[0] - v)) ? c : b), null);
    const bx = best(xs, x0), by = best(ys, y0);
    if (bx) { x = bx[0]; gx = bx[1]; }
    if (by) { y = by[0]; gy = by[1]; }
  }
  if (mode === "grid" || mode === "edges+grid") {
    const st = Math.max(1, E.step);
    if (gx === null) x = Math.round(x0 / st) * st;
    if (gy === null) y = Math.round(y0 / st) * st;
  }
  return { x: Math.round(x * 100) / 100, y: Math.round(y * 100) / 100, gx, gy };
}

function drawGuides(gx, gy) {
  const svg = $("layer-svg");
  svg.querySelectorAll(".guide").forEach((e) => e.remove());
  const G = geom(), ext = Math.max(G.F, G.D) * 0.1;
  if (gx !== null) el("line", { x1: gx, x2: gx, y1: G.ohD + ext, y2: -(G.D + G.ohD + ext), class: "guide" }, svg);
  if (gy !== null) el("line", { y1: -gy, y2: -gy, x1: -G.ohF - ext, x2: G.F + G.ohF + ext, class: "guide" }, svg);
}

function onSvgDown(ev) {
  const E = S.edit;
  if (!E || S.play || ev.button > 0) return;
  const t = ev.target.closest && ev.target.closest("rect.case");
  const L = curLayer();
  if (E.ordering) {
    if (t) orderClick(Number(t.dataset.i));
    return;
  }
  if (!t || L.source !== "own") {
    if (E.sel !== null) { E.sel = null; renderLayer(); }
    return;
  }
  ev.preventDefault();
  const k = Number(t.dataset.i);
  const b = L.boxes[k];
  const p = svgPoint(ev);
  E.sel = k;
  S.drag = { k, rot: b[2], ox: p.x - b[0], oy: p.y - b[1], moved: false, sx: ev.clientX, sy: ev.clientY };
  renderLayer();
}

function onTrayDown(ev) {
  if (!S.edit || ev.button > 0 || curLayer().source !== "own" || S.edit.ordering) return;
  ev.preventDefault();
  const rot = Number(ev.currentTarget.dataset.rot);
  const [w, h] = dims(rot);
  S.drag = { k: -1, rot, ox: w / 2, oy: h / 2, moved: false, sx: ev.clientX, sy: ev.clientY, ghost: null };
}

function onMove(ev) {
  const d = S.drag;
  if (!d) return;
  if (!d.moved && Math.hypot(ev.clientX - d.sx, ev.clientY - d.sy) < 3) return;
  d.moved = true;
  const svg = $("layer-svg");
  const [w, h] = dims(d.rot);
  const p = svgPoint(ev);
  const pos = snapPos(d.k, p.x - d.ox, p.y - d.oy, w, h);
  const box = { x0: pos.x, y0: pos.y, w, h };
  let rect;
  if (d.k < 0) {
    if (!insideSvg(ev)) {
      if (d.ghost) { d.ghost.remove(); d.ghost = null; }
      drawGuides(null, null);
      return;
    }
    if (!d.ghost) d.ghost = R(0, 0, w, h, "case ghost", svg);
    rect = d.ghost;
  } else {
    rect = svg.querySelector(`rect[data-i="${d.k}"]`);
    curLayer().boxes[d.k] = [pos.x, pos.y, d.rot];
    const t = svg.querySelector(`text[data-t="${d.k}"]`);
    if (t) { t.setAttribute("x", pos.x + w / 2); t.setAttribute("y", -(pos.y + h / 2)); t.textContent = ""; }
    svg.querySelectorAll(".labelside, .appr, .appr-head.a").forEach((e) => e.remove());
  }
  d.pos = pos;
  rect.setAttribute("x", pos.x);
  rect.setAttribute("y", -(pos.y + h));
  const others = resolveLayer(S.layer).filter((_, j) => j !== d.k);
  rect.classList.toggle("bad", outside(box) || others.some((o) => overlap(box, o) > 1));
  drawGuides(pos.gx, pos.gy);
}

function onUp(ev) {
  const d = S.drag;
  if (!d) return;
  S.drag = null;
  const L = curLayer();
  if (d.k < 0) {
    if (d.ghost) d.ghost.remove();
    if (d.moved && d.pos && insideSvg(ev)) {
      L.boxes.push([d.pos.x, d.pos.y, d.rot]);
      L.order = null;
      S.edit.sel = L.boxes.length - 1;
      changedLayout();
    } else {
      drawGuides(null, null);
    }
    return;
  }
  if (d.moved) changedLayout();
  else renderLayer();
}

function turnSelected() {
  const E = S.edit, L = curLayer();
  if (E.sel === null || L.source !== "own") return;
  const [x0, y0, rot] = L.boxes[E.sel];
  const [w, h] = dims(rot), nr = rot === 0 ? 90 : 0, [w2, h2] = dims(nr);
  L.boxes[E.sel] = [Math.round((x0 + (w - w2) / 2) * 100) / 100, Math.round((y0 + (h - h2) / 2) * 100) / 100, nr];
  changedLayout();
}

function removeSelected() {
  const E = S.edit, L = curLayer();
  if (E.sel === null || L.source !== "own") return;
  L.boxes.splice(E.sel, 1);
  L.order = null;
  E.sel = null;
  changedLayout();
}

function nudge(dx, dy) {
  const E = S.edit, L = curLayer();
  if (E.sel === null || L.source !== "own") return;
  const b = L.boxes[E.sel];
  L.boxes[E.sel] = [Math.round((b[0] + dx) * 100) / 100, Math.round((b[1] + dy) * 100) / 100, b[2]];
  changedLayout();
}

function orderClick(k) {
  const E = S.edit;
  if (!E.orderTmp.includes(k)) E.orderTmp.push(k);
  if (E.orderTmp.length === curLayer().boxes.length) finishOrder();
  else renderLayer();
}

function finishOrder() {
  const E = S.edit;
  E.ordering = false;
  if (E.orderTmp.length) curLayer().order = E.orderTmp.slice();
  E.orderTmp = [];
  changedLayout();
}

// The 1-based layer a copy finally comes from.
function rootOf(n) {
  let L = S.edit.layers[n - 1];
  while (L.source === "copy") { n = L.of; L = S.edit.layers[n - 1]; }
  return n;
}

// A new top layer that continues the alternation: a copy of the layer two below it (of layer 1 on a single layer).
function nextLayer() {
  const n = S.edit.layers.length;
  return { source: "copy", of: n >= 2 ? rootOf(n - 1) : 1 };
}

function stackFits(layers) {
  const i = S.inputs, ss = i.stack.slipSheet;
  let z = 0, count = 0;
  const saved = S.edit.layers;
  S.edit.layers = layers;
  try {
    layers.forEach((L, k) => {
      const n = k + 1;
      const slip = ss.where === "bottom" ? n === 1 : ss.where === "every" ? (n - 1) % ss.every === 0 : false;
      z += (slip ? ss.thickness : 0) + i.case.height;
      count += resolveLayer(k).length;
    });
  } finally {
    S.edit.layers = saved;
  }
  return z <= i.pallet.maxLoadHeight + 1e-6 && count * i.case.weight <= i.pallet.maxLoadWeight + 1e-6;
}

function addLayer() {
  S.edit.layers.push(nextLayer());
  S.layer = S.edit.layers.length - 1;
  changedLayout();
}

function fillLayers() {
  const E = S.edit;
  let added = 0;
  while (E.layers.length < 100) {
    const next = E.layers.concat([nextLayer()]);
    if (!stackFits(next)) break;
    E.layers.push(next[next.length - 1]);
    added++;
  }
  banner(added ? `${added} layer(s) added: ${E.layers.length} in all` : "No more layers fit the load height and weight", !!added);
  S.layer = E.layers.length - 1;
  if (added) changedLayout();
}

function removeLayer() {
  const E = S.edit;
  if (E.layers.length === 1) return;
  const gone = S.layer + 1;
  E.layers.forEach((L, k) => {           // layers that come from the removed one keep their cases as their own
    if (L.source !== "own" && L.of === gone) {
      E.layers[k] = { source: "own", boxes: resolveLayer(k).map((b) => [b.x0, b.y0, b.rot]), order: null };
    }
  });
  E.layers.splice(S.layer, 1);
  E.layers.forEach((L) => { if (L.source !== "own" && L.of > gone) L.of -= 1; });
  S.layer = Math.min(S.layer, E.layers.length - 1);
  E.sel = null;
  changedLayout();
}

function setSource() {
  const E = S.edit, L = curLayer(), want = $("ed-source").value;
  if (want === L.source) return;
  if (want === "own") {
    E.layers[S.layer] = { source: "own", boxes: resolveLayer(S.layer).map((b) => [b.x0, b.y0, b.rot]), order: null };
  } else {
    if (L.source === "own" && L.boxes.length && !confirm("Replace this layer's own cases?")) { renderEditBar(); return; }
    // a copy: of the layer two below (the alternation); turned or mirrored: from the layer below
    const of = L.source !== "own" ? L.of : want === "copy" ? (S.layer >= 2 ? rootOf(S.layer - 1) : 1) : S.layer;
    E.layers[S.layer] = { source: want, of };
  }
  E.sel = null;
  changedLayout();
}

function initEditor() {
  $("layer-svg").addEventListener("pointerdown", onSvgDown);
  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", onUp);
  document.querySelectorAll(".tray").forEach((b) => b.addEventListener("pointerdown", onTrayDown));
  $("edit-start").onclick = () => { if (S.cand) startEdit(layoutFromCandidate(S.cand)); };
  $("blank").onclick = async () => {
    if (!leaveEdit()) return;
    S.layer = 0;
    await startEdit(blankLayout());
  };
  $("ed-done").onclick = async () => {
    await flushEval();
    stopEdit();
    if (S.cand) { renderFacts(S.cand); renderLayer(); }
  };
  $("ed-turn").onclick = turnSelected;
  $("ed-remove").onclick = removeSelected;
  $("ed-clear").onclick = () => {
    const L = curLayer();
    if (L.source !== "own" || !L.boxes.length || !confirm(`Remove all ${L.boxes.length} cases of layer ${S.layer + 1}?`)) return;
    L.boxes = [];
    L.order = null;
    S.edit.sel = null;
    changedLayout();
  };
  $("ed-snap").onchange = () => { S.edit.snap = $("ed-snap").value; store("snap", S.edit.snap); renderEditBar(); };
  $("ed-step").onchange = () => {
    const v = Number($("ed-step").value);
    if (v >= 1) { S.edit.step = v; store("step", String(v)); }
  };
  $("ed-source").onchange = setSource;
  $("ed-of").onchange = () => { curLayer().of = Number($("ed-of").value); changedLayout(); };
  $("ed-add").onclick = addLayer;
  $("ed-del").onclick = () => { if (confirm(`Remove layer ${S.layer + 1}?`)) removeLayer(); };
  $("ed-fill").onclick = fillLayers;
  $("ed-order").onclick = () => {
    const E = S.edit;
    if (E.ordering) { finishOrder(); return; }
    E.ordering = true;
    E.orderTmp = [];
    E.sel = null;
    renderLayer();
  };
  $("ed-auto").onclick = () => {
    const E = S.edit;
    E.ordering = false;
    E.orderTmp = [];
    curLayer().order = null;
    changedLayout();
  };
  document.addEventListener("keydown", (ev) => {
    if (!S.edit || $("view-editor").hidden || /^(INPUT|SELECT|TEXTAREA)$/.test(ev.target.tagName)) return;
    const st = ev.shiftKey ? 1 : (S.edit.snap === "grid" || S.edit.snap === "edges+grid" ? S.edit.step : 1);
    const keys = {
      r: turnSelected, R: turnSelected, Delete: removeSelected, Backspace: removeSelected,
      ArrowLeft: () => nudge(-st, 0), ArrowRight: () => nudge(st, 0),
      ArrowUp: () => nudge(0, st), ArrowDown: () => nudge(0, -st),      // up = away from the robot
      Escape: () => {
        if (S.edit.ordering) { S.edit.ordering = false; S.edit.orderTmp = []; }
        S.edit.sel = null;
        renderLayer();
      },
    };
    if (keys[ev.key]) { ev.preventDefault(); keys[ev.key](); }
  });
}

// ---------------------------------------------------------------------------------------------------
// views, state, start

function showView(name) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.view === name));
  $("view-editor").hidden = name !== "editor";
  $("view-patterns").hidden = name !== "patterns";
}
document.querySelectorAll(".tab").forEach((t) => { t.onclick = () => showView(t.dataset.view); });

async function poll() {
  try {
    const s = await api("GET", "/state");
    $("conn").textContent = s.connected ? "Data Layer connected" : "Data Layer offline";
    $("conn").title = s.connected ? "The app is connected to the ctrlX Data Layer: saved patterns can be read there"
      : "The app is not connected to the ctrlX Data Layer: the PLC cannot read patterns now";
    $("conn").className = "chip " + (s.connected ? "ok" : "bad");
    if (s.active !== S.library.active) await refreshLibrary();
  } catch (e) {
    $("conn").textContent = "App not reachable";
    $("conn").title = "The browser gets no answer from the palletizer app";
    $("conn").className = "chip bad";
  }
}

async function start() {
  S.options = await api("GET", "/options");
  $("preset").innerHTML = Object.entries(S.options.presets)
    .map(([k, p]) => `<option value="${k}">${esc(p.name)}</option>`).join("");
  const cfg = await api("GET", "/config");
  const last = cfg.lastInputs && Object.keys(cfg.lastInputs).length ? cfg.lastInputs : S.options.defaults;
  fillForm(last);
  const changed = () => {
    formRules();
    if (S.edit) scheduleEval();
    if (S.cand) setStale(true);
  };
  document.querySelectorAll("#setup input, #setup select").forEach((e) => {
    e.addEventListener("change", changed);
    if (e.type === "number" || e.type === "text") e.addEventListener("input", changed);
  });
  $("setup").addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && ev.target.tagName === "INPUT") { ev.preventDefault(); generate(); }
  });
  $("generate").onclick = generate;
  initEditor();
  await refreshLibrary();
  if (location.pathname.replace(/\/$/, "").endsWith("/patterns")) showView("patterns");
  await generate();
}

start().catch((e) => banner(e.message));
every(2000, poll);
