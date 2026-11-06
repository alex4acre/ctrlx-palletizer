# SPDX-License-Identifier: MIT

"""The palletizer/patterns/** branch (docs/design.md section 7), served by app/wildcard.py.

The table comes from the pattern library (app/library.py: {id: {ver: [[array, ...] per layer]}}); demo_table()
is a made-up one for the real-library check (tests/integration/wildcard_check.py).

  palletizer/patterns                                  browse: pattern ids
  palletizer/patterns/<id>                             browse: versions
  palletizer/patterns/<id>/<ver>/layer-count           int64
  palletizer/patterns/<id>/<ver>/place-count           int64
  palletizer/patterns/<id>/<ver>/layer/<l>/place-count int64
  palletizer/patterns/<id>/<ver>/layer/<l>/place/<p>   array-of-float64 (place array, format 1)
  palletizer/patterns/<id>/<ver>/place/<n>             the same array by running number

Indexes are 1-based. Place array: x, y, z, c, dx, dy, dz, layer, place in layer, running number, slip sheet,
pick group, a, b.
"""

from app.tree import Branch, Leaf

FORMAT = 1


def demo_table(version="v1", layers=3, per_layer=4, pattern="case-a"):
    """{id: {ver: [[place array, ...] per layer]}}: made-up positions, easy to recognise in a read."""
    places, n = [], 0
    for lay in range(1, layers + 1):
        row = []
        for p in range(1, per_layer + 1):
            n += 1
            row.append([100.0 * p, 50.0 * lay, 250.0 * lay, 90.0 * (p % 2), 0.0, 0.0, 50.0,
                        float(lay), float(p), float(n), 0.0, 0.0, 0.0, 0.0])
        places.append(row)
    return {pattern: {version: places}}


def index(text, count):
    if not text.isdigit() or not 1 <= int(text) <= count:
        raise KeyError(text)
    return int(text) - 1


class Patterns:

    def __init__(self, table=None, source=None):
        """source: a function giving the current table (the library's); otherwise the fixed table (or the demo)."""
        self.table = demo_table() if table is None else table
        self.source = source

    def resolve(self, parts):
        t = self.source() if self.source else self.table   # one reference: a swap is atomic for a reader
        if not parts:
            return Branch(sorted(t), "Saved pallet patterns")
        versions = t[parts[0]]
        if len(parts) == 1:
            return Branch(sorted(versions, key=lambda v: (len(v), v)), "Versions of the pattern")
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
            return Leaf("array-of-float64", "Place array (x y z c dx dy dz layer place n slip group a b)",
                        flat[index(rest[1], len(flat))])
        if rest == ["layer"]:
            return Branch([str(i) for i in range(1, len(layers) + 1)], "Layers, 1 = bottom")
        if rest[0] == "layer" and len(rest) >= 2:
            row = layers[index(rest[1], len(layers))]
            if len(rest) == 2:
                return Branch(["place", "place-count"], "Layer")
            if rest[2:] == ["place-count"]:
                return Leaf("int64", "Cases in the layer", len(row))
            if rest[2:] == ["place"]:
                return Branch([str(i) for i in range(1, len(row) + 1)], "Places in the layer")
            if len(rest) == 4 and rest[2] == "place":
                return Leaf("array-of-float64", "Place array (x y z c dx dy dz layer place n slip group a b)",
                            row[index(rest[3], len(row))])
        raise KeyError("/".join(parts))
