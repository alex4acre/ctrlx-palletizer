#!/usr/bin/env python3
# SPDX-License-Identifier: MIT

"""Spike: app/wildcard.py against the REAL Data Layer library with a local broker. Answers the questions from
docs/design.md section 7 before the palletizer is built on it:

  - a "<root>/patterns/**" registration next to fixed nodes under the same root
  - browse at every level (root, branch, deep), metadata types (folder / int64 / array-of-float64)
  - reading a place array, an unknown address, a write to a read-only node
  - swapping the table in memory takes effect on the next read
  - several clients reading at the same time; read time per node

Run from tests/integration/dl_check.py (dl_container.sh check), or alone in the container.
"""

import os
import sys
import threading
import time

import ctrlxdatalayer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from app.framework.bus import BusError, DatalayerBus  # noqa: E402
from app.framework.provider import NodeRegistry  # noqa: E402
from app.wildcard import Branch, Leaf, WildcardBranch  # noqa: E402

R = "palletizer"


def make_table(version, layers=3, per_layer=4):
    """{id: {ver: [[place array, ...] per layer]}}"""
    places = []
    n = 0
    for lay in range(1, layers + 1):
        row = []
        for p in range(1, per_layer + 1):
            n += 1
            row.append([100.0 * p, 50.0 * lay, 250.0 * lay, 90.0 * (p % 2), 0, 0, 50, lay, p, n, 0, 0, 0, 0])
        places.append(row)
    return {"case-a": {version: places}}


class Patterns:
    def __init__(self):
        self.table = make_table("v1")

    def resolve(self, parts):
        t = self.table                                    # one reference: a swap is atomic for a reader
        if not parts:
            return Branch(sorted(t), "Saved pallet patterns")
        versions = t[parts[0]]
        if len(parts) == 1:
            return Branch(sorted(versions), "Versions")
        layers = versions[parts[1]]
        flat = [p for row in layers for p in row]
        rest = parts[2:]
        if not rest:
            return Branch(["layer", "layer-count", "place", "place-count"], "Pattern version")
        if rest == ["layer-count"]:
            return Leaf("int64", "Number of layers", len(layers))
        if rest == ["place-count"]:
            return Leaf("int64", "Cases on the pallet", len(flat))
        if rest == ["place"]:
            return Branch([str(i) for i in range(1, len(flat) + 1)], "Places by running number")
        if len(rest) == 2 and rest[0] == "place":
            return Leaf("array-of-float64", "Place array", flat[index(rest[1], len(flat))])
        if rest == ["layer"]:
            return Branch([str(i) for i in range(1, len(layers) + 1)], "Layers")
        if rest[0] == "layer" and len(rest) >= 2:
            row = layers[index(rest[1], len(layers))]
            if len(rest) == 2:
                return Branch(["place", "place-count"], "Layer")
            if rest[2:] == ["place-count"]:
                return Leaf("int64", "Cases in the layer", len(row))
            if rest[2:] == ["place"]:
                return Branch([str(i) for i in range(1, len(row) + 1)], "Places in the layer")
            if len(rest) == 4 and rest[2] == "place":
                return Leaf("array-of-float64", "Place array", row[index(rest[3], len(row))])
        raise KeyError("/".join(parts))


def index(text, count):
    if not text.isdigit() or not 1 <= int(text) <= count:
        raise KeyError(text)
    return int(text) - 1


def run(check):
    system = ctrlxdatalayer.system.System("")
    system.start(True)
    provider = system.factory().create_provider("ipc://")
    check(provider.start() == ctrlxdatalayer.variant.Result.OK, "wildcard: provider started")
    bus = DatalayerBus(system, "ipc://")
    patterns = Patterns()
    registry = NodeRegistry(provider, R, log=print)
    registry.add("format", "Place array layout version", "int64", lambda: 1)
    registry.add("active/pattern", "Active pattern", "string", lambda: "case-a/v1")
    branch = WildcardBranch(provider, f"{R}/patterns", patterns.resolve, log=print)
    result = branch.register()
    check(result == ctrlxdatalayer.variant.Result.OK, f"wildcard: register {branch.address} -> {result}")
    time.sleep(0.5)
    P = f"{R}/patterns/case-a/v1"
    try:
        def expect(fn, text, want):
            try:
                got = fn()
                check(got == want, f"{text} -> {got!r}")
            except BusError as e:
                check(False, f"{text} -> {e.code}")

        def expect_error(fn, text, codes):
            try:
                got = fn()
                check(False, f"{text} should fail, got {got!r}")
            except BusError as e:
                check(e.code in codes, f"{text} -> {e.code}")

        # browse: fixed nodes and the wildcard branch side by side
        expect(lambda: sorted(bus.browse(R)), f"browse {R}", ["active", "format", "patterns"])
        expect(lambda: bus.browse(f"{R}/active"), f"browse {R}/active", ["pattern"])
        expect(lambda: bus.browse(f"{R}/patterns"), f"browse {R}/patterns", ["case-a"])
        expect(lambda: bus.browse(f"{R}/patterns/case-a"), "browse a pattern", ["v1"])
        expect(lambda: bus.browse(P), "browse a version", ["layer", "layer-count", "place", "place-count"])
        expect(lambda: bus.browse(f"{P}/layer"), "browse layers", ["1", "2", "3"])
        expect(lambda: bus.browse(f"{P}/layer/2/place"), "browse places of layer 2", ["1", "2", "3", "4"])
        expect(lambda: bus.browse(f"{P}/place/5"), "browse a value node (no children)", [])

        # reads
        expect(lambda: bus.read(f"{R}/format"), "read fixed node format", 1)
        expect(lambda: bus.read(f"{P}/layer-count"), "read layer-count (int64)", 3)
        expect(lambda: bus.read(f"{P}/place-count"), "read place-count (int64)", 12)
        expect(lambda: bus.read_typed(f"{P}/layer/2/place/3")[0], "type of a place array", "array_float64")
        expect(lambda: bus.read(f"{P}/layer/2/place/3"), "read layer 2 place 3",
               [300.0, 100.0, 500.0, 90.0, 0.0, 0.0, 50.0, 2.0, 3.0, 7.0, 0.0, 0.0, 0.0, 0.0])
        expect(lambda: bus.read(f"{P}/place/7"), "read running number 7 (same array)", bus.read(f"{P}/layer/2/place/3"))

        # metadata
        def meta(address):
            m = bus.metadata(address)
            return m["nodeClass"], m["references"].get("readType", "")
        expect(lambda: meta(f"{P}/place/7"), "metadata of a place", ("Variable", "types/datalayer/array-of-float64"))
        expect(lambda: meta(f"{P}/layer-count"), "metadata of layer-count", ("Variable", "types/datalayer/int64"))
        expect(lambda: meta(f"{P}/layer")[0], "metadata of a branch", "Folder")
        expect(lambda: bus.metadata(f"{P}/place/7")["description"], "description of a place", "Place array")

        # errors
        bad = ("DL_INVALID_ADDRESS",)
        expect_error(lambda: bus.read(f"{P}/place/13"), "read place 13 of 12", bad)
        expect_error(lambda: bus.read(f"{P}/layer/0/place/1"), "read layer 0", bad)
        expect_error(lambda: bus.read(f"{R}/patterns/nope/v1/place/1"), "read an unknown pattern", bad)
        expect_error(lambda: bus.browse(f"{R}/patterns/nope"), "browse an unknown pattern", bad)
        expect_error(lambda: bus.write(f"{P}/place/1", [0.0] * 14), "write a place (read-only)",
                     ("DL_PERMISSION_DENIED",))

        # swap: a new table takes effect on the next read
        patterns.table = {**make_table("v1"), **{"case-a": {**make_table("v1")["case-a"], **make_table("v2", 2, 5)["case-a"]}}}
        expect(lambda: bus.browse(f"{R}/patterns/case-a"), "after swap: versions", ["v1", "v2"])
        expect(lambda: bus.read(f"{R}/patterns/case-a/v2/place-count"), "after swap: v2 place-count", 10)
        expect(lambda: bus.read(f"{P}/place-count"), "after swap: v1 unchanged", 12)

        # timing: one client
        n = 500
        t0 = time.perf_counter()
        for i in range(n):
            bus.read(f"{P}/place/{i % 12 + 1}")
        ms = (time.perf_counter() - t0) * 1000 / n
        check(ms < 20, f"timing: {n} reads, {ms:.2f} ms per read (one client, local broker)")

        # several clients at once (each has its own connection)
        errors, counts = [], []

        def reader(k):
            b = DatalayerBus(system, "ipc://")
            try:
                c = 0
                for i in range(200):
                    want = float(((i + k) % 12) + 1)
                    got = b.read(f"{P}/place/{int(want)}")
                    if got[9] != want:
                        errors.append(f"client {k}: place {want} -> {got[9]}")
                    c += 1
                counts.append(c)
            except Exception as e:
                errors.append(f"client {k}: {e}")
            finally:
                b.close()
        threads = [threading.Thread(target=reader, args=(k,)) for k in range(4)]
        t0 = time.perf_counter()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        ms = (time.perf_counter() - t0) * 1000
        check(not errors and sum(counts) == 800, f"4 clients x 200 reads in {ms:.0f} ms, wrong answers: {errors[:3]}")
    finally:
        branch.unregister()
        registry.clear()
        bus.close()
        provider.stop()
        provider.close()
        system.stop(True)


if __name__ == "__main__":
    failures = []

    def check(cond, text):
        print(("ok   " if cond else "FAIL ") + text, flush=True)
        if not cond:
            failures.append(text)
    run(check)
    print("FAILED: " + "; ".join(failures) if failures else "ALL OK", flush=True)
    sys.exit(1 if failures else 0)
