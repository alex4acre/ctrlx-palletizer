#!/usr/bin/env python3
# SPDX-License-Identifier: MIT

"""End-to-end UI check in headless Firefox (tests/framework/uidriver.py), against the simulated ctrlX.

    PALLETIZER_FAKE=1 PALLETIZER_DATA=<a folder that doesn't exist yet> python3 -m app.main   # a FRESH backend each run
    /snap/bin/firefox.geckodriver --port 4444
    python3 tests/ui/ui_check.py <screenshot folder>    # with the Firefox snap: a folder under ~/snap/firefox/common

Stop the backend and geckodriver by PID afterwards.
"""

import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import app  # noqa: E402
from tests.framework.uidriver import Browser  # noqa: E402

PORT = int(os.environ.get(app.ENV + "_PORT", app.PORT))
URL = f"http://127.0.0.1:{PORT}/{app.NAME}/"


# synthetic pointer events in view coordinates (mm; x along the front, y away from the robot)
POINTER_JS = """
window.T = {
  at(vx, vy) { const svg = $('layer-svg'); const pt = svg.createSVGPoint(); pt.x = vx; pt.y = -vy;
               const p = pt.matrixTransform(svg.getScreenCTM()); return [p.x, p.y]; },
  ev(type, target, x, y) { target.dispatchEvent(new PointerEvent(type, {bubbles: true, cancelable: true, clientX: x,
               clientY: y, button: 0, pointerId: 1, isPrimary: true})); },
  drag(target, vx, vy) { const r = target.getBoundingClientRect(); const sx = r.left + r.width / 2, sy = r.top + r.height / 2;
               this.ev('pointerdown', target, sx, sy); const [x, y] = this.at(vx, vy);
               for (let k = 1; k <= 5; k++) this.ev('pointermove', document.elementFromPoint(sx + (x - sx) * k / 5, sy + (y - sy) * k / 5) || document.body, sx + (x - sx) * k / 5, sy + (y - sy) * k / 5);
               this.ev('pointerup', document.elementFromPoint(x, y) || document.body, x, y); },
  key(k) { document.body.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true})); },
  cases() { return document.querySelectorAll('#layer-svg rect.case').length; },
  fresh() { return S.edit && S.edit.evalSeq === S.edit.seq; },
};
"""

b = Browser(screenshots=sys.argv[1] if len(sys.argv) > 1 else None, width=1440, height=1000)
try:
    b.open(URL + "?token=dev")
    b.check(b.until("$('conn').classList.contains('ok')"), "connection chip is green")
    b.check(b.until("document.querySelectorAll('.cand').length >= 2"), "candidates are shown")
    b.check(b.until("document.querySelectorAll('#layer-svg rect.case').length === 8"), "layer view: 8 cases on EUR")
    b.check(b.text("#bound").startswith("Upper bound"), "upper bound shown")
    b.shot("1-editor")
    # a smaller case: the candidates follow the inputs
    b.set_value("[data-path='case.length']", "300")
    b.set_value("[data-path='case.width']", "200")
    b.check(b.until("!$('stale-hint').hidden && $('candidates').classList.contains('stale')"),
            "changed inputs dim the old results, no automatic generate")
    b.check(b.js("return document.querySelectorAll('#layer-svg rect.case').length") == 8, "still the old layout")
    b.check(b.js("const r = $('generate').getBoundingClientRect(); return r.top >= 0 && r.bottom < 200"),
            "Generate is at the top")
    time.sleep(0.4)                                   # let the fade finish
    b.shot("1b-stale")
    b.click("#generate")
    b.check(b.until("document.querySelectorAll('#layer-svg rect.case').length === 16"), "300 x 200: 16 per layer")
    b.check(b.until("$('stale-hint').hidden && $('busy').hidden"), "stale hint and busy overlay gone")
    b.set_value("[data-path='case.labelFace']", "length-side")
    b.js("const e = document.querySelector(\"[data-path='case.height']\"); "
         "e.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))")
    b.check(b.until("document.querySelectorAll('#layer-svg line.labelside').length > 0"), "label sides drawn")
    # a slow core: the spinner covers the page while the call runs
    b.js("window._fetch = window.fetch; window.fetch = (...a) => new Promise((r) => setTimeout(() => r(window._fetch(...a)), 1500));")
    b.click("#generate")
    b.check(b.until("!$('busy').hidden && $('generate').disabled", 3), "spinner shown during a slow generate")
    b.shot("1c-spinner")
    b.check(b.until("$('busy').hidden && !$('generate').disabled", 8), "spinner gone when the answer is in")
    b.js("window.fetch = window._fetch;")
    # small cases (the 100 x 100 that hung 0.2.1) come back quickly
    b.set_value("[data-path='case.length']", "100")
    b.set_value("[data-path='case.width']", "100")
    b.click("#generate")
    b.check(b.until("document.querySelectorAll('#layer-svg rect.case').length === 96 && $('busy').hidden", 10),
            "100 x 100: 96 per layer")
    b.set_value("[data-path='case.length']", "30")
    b.set_value("[data-path='case.width']", "20")
    b.click("#generate")
    b.check(b.until("!$('banner').hidden && $('banner').textContent.includes('at most 600')", 10), "tiny case refused")
    b.set_value("[data-path='case.length']", "300")
    b.set_value("[data-path='case.width']", "200")
    b.click("#generate")
    b.check(b.until("document.querySelectorAll('#layer-svg rect.case').length === 16 && $('busy').hidden", 10),
            "back to 300 x 200")
    # second candidate, layer 2 shows the layer below
    b.click("#cand-1")
    b.check(b.until("$('cand-1').classList.contains('sel')"), "second candidate selected")
    b.click("#cand-0")
    b.click("#layer-next")
    b.check(b.until("$('layer-label').textContent.startsWith('Layer 2')"), "layer stepper")
    b.check(b.until("document.querySelectorAll('#layer-svg rect.below').length === 16"), "layer below drawn dashed")
    # hover a case: details + approach arrow
    b.js("document.querySelector('#layer-svg rect.case').dispatchEvent(new MouseEvent('mouseenter'))")
    b.check(b.until("$('place-info').textContent.includes('X Y Z')"), "case details on hover")
    b.check(b.until("document.querySelectorAll('#layer-svg .appr').length === 1"), "approach arrow on hover")
    b.shot("2-layer2-hover")
    # playback: step through the first cases
    b.click("#play-reset")
    for _ in range(5):
        b.click("#play-step")
    b.check(b.until("$('play-pos').textContent === 'case 5 of ' + document.querySelector('#cand-0 .big').textContent.match(/(\\d+) total/)[1]"),
            "playback steps")
    b.check(b.until("document.querySelectorAll('#layer-svg rect.case.done').length === 4 && "
                    "document.querySelectorAll('#layer-svg rect.case.cur').length === 1"), "placed / next shown")
    b.shot("3-playback")
    # save and activate
    b.set_value("#save-name", "Case A on EUR")
    b.check(b.js("return $('save-id').value") == "case-a-on-eur", "id follows the name")
    b.click("#save-activate")
    b.check(b.until("$('active-chip').textContent === 'Active: case-a-on-eur/v1'"), "saved and active")
    b.check(b.until("$('dl-paths').textContent.includes('palletizer/patterns/case-a-on-eur/v1/')"), "Data Layer paths")
    b.check(b.until("$('dl-state').textContent.includes('active')"), "published and active")
    b.shot("4-saved")
    b.click("#save")
    b.check(b.until("$('saved-as').textContent.includes('case-a-on-eur/v2')"), "save again: version 2")
    # patterns page
    b.click("#tab-patterns")
    b.check(b.until("document.querySelectorAll('#pattern-table tbody tr').length === 2"), "patterns page: 2 versions")
    b.shot("5-patterns")
    b.js("[...document.querySelectorAll('#pattern-table tbody tr')].find(r => r.textContent.includes('v2'))"
         ".querySelector('[data-a=activate]').click()")
    b.check(b.until("$('active-chip').textContent === 'Active: case-a-on-eur/v2'"), "activate v2")
    b.js("document.querySelector('#pattern-table tbody tr [data-a=open]').click()")
    b.check(b.until("!$('view-editor').hidden && $('cand-title').textContent.startsWith('case-a-on-eur/v2')"),
            "open a saved version in the editor")
    # hand-built layouts: edit the saved version (300 x 200, 16 per layer)
    b.js(POINTER_JS)
    b.click("#edit-start")
    b.check(b.until("!$('edit-bar').hidden && T.fresh() && document.querySelectorAll('#layer-svg rect.case.grab').length === 16"),
            "editor open with the 16 cases of layer 1")
    b.shot("6-editor")
    missing = b.js("""return [...document.querySelectorAll('button, input, select, .chip, .hint[id]')]
        .filter(e => e.offsetParent !== null && !e.closest('[title]') && e.type !== 'radio')
        .map(e => e.id || e.textContent.trim().slice(0, 30) || e.outerHTML.slice(0, 60))""")
    b.check(not missing, "every visible button, field and status has a hint " + (str(missing) if missing else ""))
    b.check(b.js("return !$('tray-0').textContent.trim() && !$('ed-turn').textContent.trim() && !!$('ed-remove').querySelector('svg')"),
            "tray, turn and remove are symbols without words")
    # drag case 0 onto its neighbour: it turns red, and the core reports the overlap
    b.js("const b0 = S.edit.layers[0].boxes[0]; window._b0 = b0.slice(); "
         "T.drag(document.querySelector('#layer-svg rect[data-i=\"0\"]'), S.edit.layers[0].boxes[1][0] + 150, S.edit.layers[0].boxes[1][1] + 100)")
    b.check(b.until("T.fresh() && document.querySelectorAll('#layer-svg rect.case.bad').length >= 2"), "overlap shown in red")
    b.check(b.until("$('cand-warnings').textContent.includes('overlap')"), "overlap warning from the core")
    b.shot("7-overlap")
    # remove it (selected after the drag) with the Delete key, then drag a new one from the tray into the gap
    b.js("T.key('Delete')")
    b.check(b.until("T.fresh() && T.cases() === 15 && !$('cand-warnings').textContent.includes('overlap')"), "Delete removes the case")
    b.js("const [x0, y0, rot] = window._b0; const w = rot === 0 ? 300 : 200, h = rot === 0 ? 200 : 300; "
         "T.drag($('tray-' + rot), x0 + w / 2 + 4, y0 + h / 2 - 3)")
    b.check(b.until("T.fresh() && T.cases() === 16 && document.querySelectorAll('#layer-svg rect.case.bad').length === 0"),
            "a case dragged from the tray snaps into the gap")
    b.check(b.js("const n = S.edit.layers[0].boxes[15]; return Math.abs(n[0] - window._b0[0]) < 0.01 && Math.abs(n[1] - window._b0[1]) < 0.01"),
            "snapped exactly to the neighbours' edges")
    # turn a case with R: the core checks it at once
    b.js("S.edit.sel = 15; T.key('r')")
    b.check(b.until("T.fresh() && S.edit.layers[0].boxes[15][2] !== window._b0[2]"), "R turns the selected case")
    b.js("T.key('r')")
    b.check(b.until("T.fresh() && document.querySelectorAll('#layer-svg rect.case.bad').length === 0"), "turned back")
    # the place order by clicking: two cases, the rest automatic
    b.click("#ed-order")
    b.js("for (const i of [3, 7]) T.ev('pointerdown', document.querySelector('#layer-svg rect[data-i=\"' + i + '\"]'), 0, 0)")
    b.check(b.until("$('ed-order').textContent.includes('2 of 16')"), "order clicks counted")
    b.shot("8-order")
    b.click("#ed-order")
    b.check(b.until("T.fresh() && S.cand.layerList[0].places[0].i === 3 && S.cand.layerList[0].places[1].i === 7"),
            "hand-set order: the clicked cases come first")
    # layer 2: its own layout with one case fewer; layer 3: a copy of layer 1
    b.click("#layer-next")
    b.check(b.until("$('layer-label').textContent.includes('Layer 2') && !$('ed-of').hidden"), "layer 2 comes from layer 1")
    b.set_value("#ed-source", "own")
    b.check(b.until("T.fresh() && $('ed-of').hidden && document.querySelectorAll('#layer-svg rect.case.grab').length === 16"),
            "layer 2 detached as its own layout")
    b.js("S.edit.sel = 0; T.key('Delete')")
    b.check(b.until("T.fresh() && $('cand-facts').textContent.includes('in ' + S.edit.layers.length + ' layers')"), "layers with different counts")
    b.shot("9-layer2")
    n_layers = b.js("return S.edit.layers.length")
    b.click("#ed-add")
    b.check(b.until(f"T.fresh() && $('layer-label').textContent.includes('Layer {n_layers + 1} / {n_layers + 1}') && $('layer-label').textContent.includes('copy of layer')"),
            "+ Layer continues the alternation")
    b.click("#ed-fill")
    b.check(b.until("T.fresh() && !$('banner').hidden && /layer\\(s\\) added|No more layers fit/.test($('banner').textContent)"),
            "Add layers to max: up to the load limits (or says none fit)")
    # save it: a new version with the layout
    b.click("#save")
    b.check(b.until("$('saved-as').textContent.includes('case-a-on-eur/v3') && $('edit-bar').hidden"), "hand-built layout saved as v3")
    b.check(b.until("$('dl-paths').textContent.includes('case-a-on-eur/v3')"), "Data Layer paths of v3")
    b.click("#play-reset")
    b.click("#play-step")
    b.check(b.until("$('play-pos').textContent.startsWith('case 1 of')"), "playback of a hand-built layout")
    b.click("#play-reset")
    b.click("#tab-patterns")
    b.check(b.until("$('pattern-table').textContent.includes('by hand')"), "listed as built by hand")
    b.click("#tab-editor")
    # open it again for editing: the layout comes back, not a generated guess
    b.click("#edit-start")
    b.check(b.until("T.fresh() && S.edit.layers[1].source === 'own' && S.edit.layers[0].order.join() === '3,7'"),
            "saved layout reopens with its sources and order")
    b.click("#ed-done")
    b.check(b.until("$('edit-bar').hidden && !$('edit-start').hidden"), "Done leaves the editor")
    # a blank pallet: drag two cases in, snapping to the pallet corner and to each other
    b.click("#blank")
    b.check(b.until("!$('edit-bar').hidden && T.fresh() && T.cases() === 0"), "blank layout")
    b.js("T.drag($('tray-0'), 150 + 6, 100 + 5)")
    b.check(b.until("T.fresh() && T.cases() === 1"), "first case from the tray")
    b.check(b.js("const n = S.edit.layers[0].boxes[0]; return n[0] === 0 && n[1] === 0"), "snapped to the pallet corner")
    b.js("T.drag($('tray-90'), 300 + 100 + 7, 150 - 4)")
    b.check(b.until("T.fresh() && T.cases() === 2"), "second case, turned")
    b.check(b.js("const n = S.edit.layers[0].boxes[1]; return n[0] === 300 && n[1] === 0 && n[2] === 90"),
            "snapped edge to edge with the first case")
    b.shot("10-blank")
    b.set_value("#ed-snap", "off")
    b.js("T.drag($('tray-0'), 900 + 3, 600 + 3)")
    b.check(b.until("T.fresh() && T.cases() === 3"), "third case with snapping off")
    b.check(b.js("const n = S.edit.layers[0].boxes[2]; return Math.abs(n[0] - 753) < 2 && Math.abs(n[1] - 503) < 2"),
            "no snapping when it is off")
    b.set_value("#ed-snap", "edges+grid")
    b.js("window.confirm = () => true")
    b.click("#generate")
    b.check(b.until("$('edit-bar').hidden && document.querySelectorAll('.cand').length >= 2"), "Generate leaves the editor")
    # an input error is shown, not swallowed
    b.set_value("[data-path='case.length']", "9000")
    b.click("#generate")
    b.check(b.until("!$('banner').hidden && $('banner').textContent.includes('case.length')"), "input error shown")
finally:
    b.close()
sys.exit(b.finish())
