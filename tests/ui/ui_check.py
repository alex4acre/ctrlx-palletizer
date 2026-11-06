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
    # an input error is shown, not swallowed
    b.set_value("[data-path='case.length']", "9000")
    b.click("#generate")
    b.check(b.until("!$('banner').hidden && $('banner').textContent.includes('case.length')"), "input error shown")
finally:
    b.close()
sys.exit(b.finish())
