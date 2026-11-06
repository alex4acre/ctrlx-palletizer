#!/usr/bin/env python3
# SPDX-License-Identifier: MIT

"""Checks the app's Data Layer nodes (app/provider.py) against the REAL ctrlX Data Layer library with a local broker
(no ctrlX needed). Needs Ubuntu 24.04 (the library needs GLIBCXX_3.4.31):

    ctrlx-baseline/tools/dl_container.sh check <app folder>       (runs tests/framework/dl_check.py first)

or by hand:  apt install ./ctrlx-datalayer-*.deb;  python3 -m venv v;  v/bin/pip install ctrlx-datalayer ctrlx-fbs
             v/bin/python tests/integration/dl_check.py
"""

import json
import os
import sys
import tempfile
import time

import ctrlxdatalayer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app  # noqa: E402
from app.core import Core  # noqa: E402
from app.framework.bus import BusError, DatalayerBus  # noqa: E402
from app.framework.provider import NodeRegistry  # noqa: E402
from app.provider import register  # noqa: E402

R = app.NAME
failures = []


def check(cond, text):
    print(("ok   " if cond else "FAIL ") + text, flush=True)
    if not cond:
        failures.append(text)


def main():
    system = ctrlxdatalayer.system.System("")
    system.start(True)                         # with a broker: this is the local Data Layer
    provider = system.factory().create_provider("ipc://")
    check(provider.start() == ctrlxdatalayer.variant.Result.OK, "provider started with a local broker")
    bus = DatalayerBus(system, "ipc://")
    tmp = tempfile.TemporaryDirectory()
    core = Core(tmp.name, bus, log=print)
    registry = NodeRegistry(provider, R, log=print)
    branch = register(registry, core)
    core.start()
    time.sleep(0.5)
    try:
        from app import generator
        r = generator.generate({})
        cand = r["candidates"][0]
        core.library.save("case-a", "Case A", r["inputs"], cand)
        core.library.save("case-a", "Case A", r["inputs"], cand)
        check(bus.is_connected(), "client connected")
        children = bus.browse(R)
        check(sorted(children) == ["active", "format", "patterns", "status"], f"browse {R} -> {children}")
        check(bus.read(f"{R}/format") == 1, "read format")
        check(bus.read(f"{R}/active/pattern") == "", "no active pattern yet")
        bus.write(f"{R}/active/pattern", "case-a")
        check(bus.read(f"{R}/active/pattern") == "case-a/v2", "write 'case-a' selects the newest version")
        bus.write(f"{R}/active/pattern", "case-a/v1")
        check(core.library.active == "case-a/v1", "write 'case-a/v1' selects that version (saved in active.json)")
        try:
            bus.write(f"{R}/active/pattern", "nope")
            check(False, "an unknown pattern is refused")
        except BusError as e:
            check(e.code == "DL_INVALID_VALUE", f"an unknown pattern is refused ({e.code})")
        check(json.loads(bus.read(f"{R}/status")).get("active") == "case-a/v1", "read status (JSON)")
        check(bus.browse(f"{R}/patterns/case-a") == ["v1", "v2"], "browse versions")
        want = cand["layerList"][0]["places"][2]["array"]
        check(bus.read(f"{R}/patterns/case-a/v1/place/3") == want, "read a saved place by running number")
        check(bus.read(f"{R}/patterns/case-a/v1/layer/1/place/3") == want, "read it by layer + place")
        check(bus.read(f"{R}/patterns/case-a/v1/place-count") == cand["total"], "read place-count")
        core.library.save("case-b", "Case B", r["inputs"], cand)
        check(bus.browse(f"{R}/patterns") == ["case-a", "case-b"], "a new save shows at once")
    finally:
        branch.unregister()
        registry.clear()
        core.stop()
        bus.close()
        provider.stop()
        provider.close()
        system.stop(True)
        tmp.cleanup()
    print("== wildcard branch (tests/integration/wildcard_check.py)", flush=True)
    import wildcard_check
    wildcard_check.run(check)
    print("FAILED: " + "; ".join(failures) if failures else "ALL OK", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
