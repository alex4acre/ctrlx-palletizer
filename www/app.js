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
};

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
  $("layer-card").classList.toggle("stale", stale);
  $("save-card").classList.toggle("stale", stale);
}

async function generate() {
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
      return { n, p: t.p, rect: t.rect, rot: t.rot, approach: t.approach, blocked: t.blocked,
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
    const s = c.scores;
    const badges = [];
    if (s.optimal) badges.push('<span class="badge ok">optimal</span>');
    if (c.blocking) badges.push('<span class="badge err">blocked path</span>');
    else if (c.warnings.length) badges.push(`<span class="badge warn">${c.warnings.length} warning${c.warnings.length > 1 ? "s" : ""}</span>`);
    el.innerHTML = `<svg></svg>
      <div class="big">${c.perLayer} <small>per layer · ${c.total} total</small></div>
      <div class="name">${esc(c.name)}</div>
      <div class="scores">
        <span>Area</span><span>${fmt(s.area, 0, " %")}</span>
        <span>Stability</span><span>${fmt(s.stability, 0, " %")}</span>
        <span>Labels out</span><span>${fmt(s.labelOut, 0, " %")}</span>
        <span>Path/case</span><span>${fmt(s.pathPerCase, 2, " m")}</span>
      </div>
      <div>${badges.join("")}</div>`;
    drawLayer(el.querySelector("svg"), c, 0, { thumb: true });
    el.onclick = () => { showCandidate(c, null); renderCandidates(); };
    box.appendChild(el);
  });
}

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
  const w = $("cand-warnings");
  w.innerHTML = c.warnings.map((t) => `<div class="warn-line">${esc(t)}</div>`).join("");
  const s = c.scores;
  $("cand-facts").innerHTML = `
    <dt>Cases</dt><dd>${c.perLayer} per layer × ${c.layers} = ${c.total}</dd>
    <dt>Layer B</dt><dd>${{ none: "same as A", rotate180: "turned 180°", "mirror-x": "mirrored left-right", "mirror-y": "mirrored front-back" }[c.layerB]}</dd>
    <dt>Stack height</dt><dd>${fmt(c.view.height, 0, " mm")}</dd>
    <dt>Area used</dt><dd>${fmt(s.area, 1, " %")}</dd>
    <dt>Stability</dt><dd>${fmt(s.stability, 0, " %")}${s.minSupport !== null ? ` (lowest support ${fmt(s.minSupport, 0, " %")})` : ""}</dd>
    <dt>Labels out</dt><dd>${fmt(s.labelOut, 0, " %")}</dd>
    <dt>Path per case</dt><dd>${fmt(s.pathPerCase, 2, " m")}</dd>`;
  renderLayer();
  renderDataLayer();
}

function renderLayer() {
  const c = S.cand;
  if (!c) return;
  const L = c.layerList[S.layer];
  $("layer-label").textContent = `Layer ${L.index} / ${c.layerList.length} · ${L.type} · top ${fmt(L.zTop, 0)} mm${L.slipSheet ? " · slip sheet" : ""}`;
  $("layer-prev").disabled = S.layer === 0;
  $("layer-next").disabled = S.layer === c.layerList.length - 1;
  drawLayer($("layer-svg"), c, S.layer, { play: S.play, hover: S.hover });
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

function drawLayer(svg, c, li, opts) {
  const v = c.view;
  const F = v.front, D = v.depth;
  const thumb = !!opts.thumb;
  const m = Math.max(F, D) * (thumb ? 0.04 : 0.13);
  const xmin = Math.min(0, -v.overhangFront) - m, xmax = Math.max(F, F + v.overhangFront) + m;
  const ymin = Math.min(0, -v.overhangDepth) - m * (thumb ? 1 : 1.6), ymax = Math.max(D, D + v.overhangDepth) + m * (thumb ? 1 : 0.35);
  svg.innerHTML = "";
  svg.setAttribute("viewBox", `${xmin} ${-ymax} ${xmax - xmin} ${ymax - ymin}`);
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
  const R = (x0, y0, w, h, cls, p) => el("rect", { x: x0, y: -(y0 + h), width: w, height: h, class: cls }, p);
  R(0, 0, F, D, "pallet", svg);
  if (v.overhangFront || v.overhangDepth) {
    R(-v.overhangFront, -v.overhangDepth, F + 2 * v.overhangFront, D + 2 * v.overhangDepth, "limit", svg);
  }
  const L = c.layerList[li];
  if (!thumb && li > 0) {
    c.layerList[li - 1].places.forEach((p) => R(p.rect[0], p.rect[1], p.rect[2], p.rect[3], "below", svg));
  }
  const fs = Math.min(...L.places.map((p) => Math.min(p.rect[2], p.rect[3]))) * 0.32;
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
    if (face !== "none" && state !== "todo") {
      // the label faces: parallel to the case length (length-side) or to its width
      const alongX = (p.rot === 0) === (face === "length-side");
      const inset = Math.min(w, h) * 0.08;
      if (alongX) {
        el("line", { x1: x0 + inset, x2: x0 + w - inset, y1: -(y0 + inset), y2: -(y0 + inset), class: "labelside" }, svg);
        el("line", { x1: x0 + inset, x2: x0 + w - inset, y1: -(y0 + h - inset), y2: -(y0 + h - inset), class: "labelside" }, svg);
      } else {
        el("line", { x1: x0 + inset, x2: x0 + inset, y1: -(y0 + inset), y2: -(y0 + h - inset), class: "labelside" }, svg);
        el("line", { x1: x0 + w - inset, x2: x0 + w - inset, y1: -(y0 + inset), y2: -(y0 + h - inset), class: "labelside" }, svg);
      }
    }
    if (!thumb) {
      const t = el("text", { x: x0 + w / 2, y: -(y0 + h / 2), class: "num " + state, "font-size": fs }, svg);
      t.textContent = p.p;
    }
  });
  if (thumb) return;
  // robot side and pallet axes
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
$("layer-prev").onclick = () => { if (S.layer > 0) { S.layer--; S.hover = null; renderLayer(); } };
$("layer-next").onclick = () => { if (S.cand && S.layer < S.cand.layerList.length - 1) { S.layer++; S.hover = null; renderLayer(); } };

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
    `<tr><td>${k}</td><td><code>${esc(path)}</code></td><td><button data-copy="${i}">Copy</button></td></tr>`).join("");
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
    const r = await busy("Saving...", () => api("POST", "/patterns/" + encodeURIComponent(id),
      { name: $("save-name").value.trim() || id, inputs: S.inputs, candidate: S.cand.id, activate }));
    banner(`Saved ${r.saved}` + (activate ? " and activated" : ""), true);
    await refreshLibrary();
    const doc = await api("GET", "/patterns/" + r.saved);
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
        <td>${v.perLayer} × ${v.layers} = ${v.total}</td>
        <td>${v.pallet.length} × ${v.pallet.width} / ${v.case.length} × ${v.case.width} × ${v.case.height}</td>
        <td class="actions">
          <button data-a="open">Open</button>
          <button data-a="activate" ${isActive ? "disabled" : ""}>Activate</button>
          <button data-a="json">JSON</button>
          <button data-a="csv">CSV</button>
          <button data-a="delete" ${isActive ? "disabled title='Activate another version first'" : ""}>Delete</button>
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
      const doc = await busy("Loading...", () => api("GET", "/patterns/" + ref));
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
    $("conn").className = "chip " + (s.connected ? "ok" : "bad");
    if (s.active !== S.library.active) await refreshLibrary();
  } catch (e) {
    $("conn").textContent = "App not reachable";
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
  const changed = () => { formRules(); if (S.cand) setStale(true); };
  document.querySelectorAll("#setup input, #setup select").forEach((e) => {
    e.addEventListener("change", changed);
    if (e.type === "number" || e.type === "text") e.addEventListener("input", changed);
  });
  $("setup").addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && ev.target.tagName === "INPUT") { ev.preventDefault(); generate(); }
  });
  $("generate").onclick = generate;
  await refreshLibrary();
  if (location.pathname.replace(/\/$/, "").endsWith("/patterns")) showView("patterns");
  await generate();
}

start().catch((e) => banner(e.message));
every(2000, poll);
