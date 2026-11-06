# SPDX-License-Identifier: MIT

"""Pallet pattern generator (docs/design.md sections 3-5): the SIMPLE version that feeds the UI until the full
optimizer exists. It makes block patterns (all cases one way round) and two-block patterns (two regions with the
cases turned 90 degrees to each other), scores them, picks layer B, orders the places and computes approach
offsets. Five-block patterns, the recursive method and the Barnes bound come with the optimizer.

Two coordinate systems:
  view    what the UI draws: x along the pallet side that faces the robot ("front"), y away from the robot,
          origin at the front-left corner of the pallet's top surface. Front length F, depth D.
  pallet  the published one: origin at the corner the pattern chooses (front-left, front-right, back-right,
          back-left, as seen from the robot), Z up, right-handed, so the corner also fixes the X direction:
          front-left X to the right, front-right X away from the robot, back-right X to the left, back-left X
          towards the robot.

A place is the centre of the case's top face. Units: mm and degrees.
"""

import copy
import math

PRESETS = {
    "eur": {"name": "EUR 1200 x 800", "length": 1200, "width": 800},
    "eur-half": {"name": "EUR half 800 x 600", "length": 800, "width": 600},
    "us": {"name": "US 48 x 40 in (1219 x 1016)", "length": 1219, "width": 1016},
    "custom": {"name": "Custom", "length": None, "width": None},
}
CORNERS = ("front-left", "front-right", "back-right", "back-left")
LAYER_B = ("auto", "none", "rotate180", "mirror-x", "mirror-y")
GOALS = ("count", "stability", "label-out", "cycle-time")
FRAMES = ("pallet", "mcs", "pcs")

DEFAULTS = {
    "pallet": {"preset": "eur", "length": 1200, "width": 800, "maxLoadHeight": 1600, "maxLoadWeight": 1000},
    "case": {"length": 400, "width": 300, "height": 250, "weight": 12.5, "labelFace": "none"},
    "fit": {"overhangLength": 0, "overhangWidth": 0, "gap": 0},
    "stack": {"layers": 5, "layerB": "auto", "slipSheet": {"where": "none", "every": 2, "thickness": 2}},
    "robot": {"faces": "length", "origin": "front-left", "pickDistance": 900},
    "approach": {"lateral": 20, "up": 50},
    "optimize": {"goal": "count", "minSupport": 70},
    "reference": {"frame": "pallet", "pcsSet": "", "offset": {"x": 0, "y": 0, "z": 0, "a": 0, "b": 0, "c": 0},
                  "output": {"frame": "same", "pcsSet": ""}},
}
TOP = 5            # candidates returned
SCORED = 16        # layouts (most cases first) that get scored
MAX_PER_LAYER = 600   # more would tie up the controller: refused with a message
EPS = 0.5          # mm: edges closer than this touch


# --- inputs ------------------------------------------------------------------------------------------

def _merge(base, extra, path=""):
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if k not in base:
            raise ValueError(f"unknown input {path}{k}")
        out[k] = _merge(base[k], v, f"{path}{k}.") if isinstance(base[k], dict) and isinstance(v, dict) else v
    return out


def _num(d, key, path, low=None, high=None, integer=False):
    v = d[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and not math.isfinite(v)):
        raise ValueError(f"{path}{key} must be a number")
    if integer and int(v) != v:
        raise ValueError(f"{path}{key} must be a whole number")
    if low is not None and v < low or high is not None and v > high:
        raise ValueError(f"{path}{key} must be from {low} to {high}")
    d[key] = int(v) if integer else float(v)


def _choice(d, key, path, choices):
    if d[key] not in choices:
        raise ValueError(f"{path}{key} must be one of: {', '.join(choices)}")


def normalize(inputs: dict) -> dict:
    """The complete, checked inputs; ValueError with a readable text for anything wrong."""
    i = _merge(DEFAULTS, inputs or {})
    p, c, f, s, r = i["pallet"], i["case"], i["fit"], i["stack"], i["robot"]
    _choice(p, "preset", "pallet.", tuple(PRESETS))
    if p["preset"] != "custom":
        p["length"], p["width"] = PRESETS[p["preset"]]["length"], PRESETS[p["preset"]]["width"]
    for k in ("length", "width"):
        _num(p, k, "pallet.", 100, 5000)
    _num(p, "maxLoadHeight", "pallet.", 10, 5000)
    _num(p, "maxLoadWeight", "pallet.", 0.1, 10000)
    for k in ("length", "width", "height"):
        _num(c, k, "case.", 5, 3000)
    _num(c, "weight", "case.", 0, 1000)
    _choice(c, "labelFace", "case.", ("none", "length-side", "width-side"))
    _num(f, "overhangLength", "fit.", -500, 500)
    _num(f, "overhangWidth", "fit.", -500, 500)
    _num(f, "gap", "fit.", 0, 200)
    if s["layers"] != "max":
        _num(s, "layers", "stack.", 1, 100, integer=True)
    _choice(s, "layerB", "stack.", LAYER_B)
    ss = s["slipSheet"]
    _choice(ss, "where", "stack.slipSheet.", ("none", "bottom", "every"))
    _num(ss, "every", "stack.slipSheet.", 1, 100, integer=True)
    _num(ss, "thickness", "stack.slipSheet.", 0, 100)
    _choice(r, "faces", "robot.", ("length", "width"))
    _choice(r, "origin", "robot.", CORNERS)
    _num(r, "pickDistance", "robot.", 0, 10000)
    _num(i["approach"], "lateral", "approach.", 0, 500)
    _num(i["approach"], "up", "approach.", 0, 2000)
    _choice(i["optimize"], "goal", "optimize.", GOALS)
    _num(i["optimize"], "minSupport", "optimize.", 0, 100)
    ref = i["reference"]
    _choice(ref, "frame", "reference.", FRAMES)
    for k in ("x", "y", "z", "a", "b", "c"):
        _num(ref["offset"], k, "reference.offset.")
    _choice(ref["output"], "frame", "reference.output.", ("same",) + FRAMES)
    if ref["frame"] == "pcs" and not str(ref["pcsSet"]).strip():
        raise ValueError("reference.pcsSet: name the PCS set")
    if ref["output"]["frame"] == "pcs" and not str(ref["output"]["pcsSet"]).strip():
        raise ValueError("reference.output.pcsSet: name the PCS set")
    if s["layers"] == "max" and c["weight"] == 0:
        pass                                  # the height limits it
    return i


# --- geometry (view coordinates) ---------------------------------------------------------------------

class Box:
    """A case in a layer: x0, y0 = front-left corner, w along x, h along y, rot 0 = case length along x."""
    __slots__ = ("x0", "y0", "w", "h", "rot")

    def __init__(self, x0, y0, w, h, rot):
        self.x0, self.y0, self.w, self.h, self.rot = x0, y0, w, h, rot

    @property
    def x1(self):
        return self.x0 + self.w

    @property
    def y1(self):
        return self.y0 + self.h

    def moved(self, dx, dy):
        return Box(self.x0 + dx, self.y0 + dy, self.w, self.h, self.rot)

    def overlap(self, o) -> float:
        ox = min(self.x1, o.x1) - max(self.x0, o.x0)
        oy = min(self.y1, o.y1) - max(self.y0, o.y0)
        return ox * oy if ox > 0 and oy > 0 else 0.0

    def key(self):
        return (round(self.x0, 1), round(self.y0, 1), round(self.w, 1), round(self.h, 1))


def _dims(case, rot):
    return (case["length"], case["width"]) if rot == 0 else (case["width"], case["length"])


def _grid(x0, y0, nx, ny, a, b, g, rot):
    return [Box(x0 + i * (a + g), y0 + j * (b + g), a, b, rot) for j in range(ny) for i in range(nx)]


def _fit(length, a, g):
    return max(0, int((length + g + 1e-6) // (a + g)))


def _centre(boxes, F, D):
    if not boxes:
        return boxes
    cx = (min(b.x0 for b in boxes) + max(b.x1 for b in boxes)) / 2
    cy = (min(b.y0 for b in boxes) + max(b.y1 for b in boxes)) / 2
    return [b.moved(F / 2 - cx, D / 2 - cy) for b in boxes]


def layouts(case, F, D, ohF, ohD, g):
    """{id: (kind, name, boxes)}: block and two-block layer patterns in view coordinates, centred on the pallet."""
    UF, UD = F + 2 * ohF, D + 2 * ohD
    out = {}
    turn = {0: "length along the front", 90: "length across"}
    for rot in (0, 90):
        a, b = _dims(case, rot)
        nx, ny = _fit(UF, a, g), _fit(UD, b, g)
        if nx and ny:
            out[f"block-{rot}"] = ("block", f"Block, {turn[rot]}", _grid(0, 0, nx, ny, a, b, g, rot))
    for r1 in (0, 90):
        r2 = 90 - r1
        a1, b1 = _dims(case, r1)
        a2, b2 = _dims(case, r2)
        # split along x: k columns of r1 at the left, the rest r2
        for k in range(1, _fit(UF, a1, g)):
            w1 = k * a1 + (k - 1) * g
            ny1, nx2, ny2 = _fit(UD, b1, g), _fit(UF - w1 - g, a2, g), _fit(UD, b2, g)
            if ny1 and nx2 and ny2:
                boxes = _grid(0, 0, k, ny1, a1, b1, g, r1) + _grid(w1 + g, 0, nx2, ny2, a2, b2, g, r2)
                out[f"split-x-{r1}-{k}"] = ("two-block", f"Two blocks side by side ({k} column{'s' if k > 1 else ''} turned)", boxes)
        # split along y: k rows of r1 at the back, the rest r2 in front
        for k in range(1, _fit(UD, b1, g)):
            h1 = k * b1 + (k - 1) * g
            nx1, nx2, ny2 = _fit(UF, a1, g), _fit(UF, a2, g), _fit(UD - h1 - g, b2, g)
            if nx1 and nx2 and ny2:
                boxes = _grid(0, 0, nx2, ny2, a2, b2, g, r2) + _grid(0, ny2 * (b2 + g), nx1, k, a1, b1, g, r1)
                out[f"split-y-{r1}-{k}"] = ("two-block", f"Two blocks front and back ({k} row{'s' if k > 1 else ''} turned)", boxes)
    return {k: (kind, name, _centre(boxes, F, D)) for k, (kind, name, boxes) in out.items()}


def transform_layer(boxes, how, F, D):
    if how in ("none", "same"):
        return list(boxes)
    out = []
    for b in boxes:
        x0, y0 = b.x0, b.y0
        if how in ("rotate180", "mirror-x"):
            x0 = F - b.x1
        if how in ("rotate180", "mirror-y"):
            y0 = D - b.y1
        out.append(Box(x0, y0, b.w, b.h, b.rot))
    return out


class _Index:
    """A grid of boxes for neighbour lookups, so checks look at nearby cases only (not at every case)."""

    def __init__(self, cell):
        self.cell, self.cells = max(float(cell), 1.0), {}

    def _span(self, x0, y0, x1, y1):
        c = self.cell
        return range(math.floor(x0 / c), math.floor(x1 / c) + 1), range(math.floor(y0 / c), math.floor(y1 / c) + 1)

    def add(self, b):
        xs, ys = self._span(b.x0, b.y0, b.x1, b.y1)
        for i in xs:
            for j in ys:
                self.cells.setdefault((i, j), []).append(b)

    def near(self, x0, y0, x1, y1):
        found = {}
        xs, ys = self._span(x0, y0, x1, y1)
        for i in xs:
            for j in ys:
                for b in self.cells.get((i, j), ()):
                    found[id(b)] = b
        return found.values()


def _cell(boxes):
    return max((max(b.w, b.h) for b in boxes), default=100.0)


def _metrics(boxes, parts):
    values, lowest = [], 100.0
    for b, ps in zip(boxes, parts):
        area = b.w * b.h
        sup = min(1.0, sum(ps) / area)
        touching = sum(1 for p in ps if p > 0.1 * area)
        values.append(sup * (1.0 if touching >= 2 else 0.6))
        lowest = min(lowest, sup * 100)
    return round(100 * sum(values) / len(values), 1), round(lowest, 1)


def support_both(a, b):
    """((stability %, lowest support %) of b resting on a, the same for a resting on b): the overlaps between two
    layers are found once (neighbours only) and used both ways."""
    index = _Index(_cell(a))
    pos = {id(box): k for k, box in enumerate(a)}
    for box in a:
        index.add(box)
    parts_a, parts_b = [[] for _ in a], [[] for _ in b]
    for j, u in enumerate(b):
        for lo in index.near(u.x0, u.y0, u.x1, u.y1):
            ov = u.overlap(lo)
            if ov > 0:
                parts_b[j].append(ov)
                parts_a[pos[id(lo)]].append(ov)
    return _metrics(b, parts_b), _metrics(a, parts_a)


def support(upper, lower):
    """(stability % , lowest support %): how the upper layer rests on the lower one."""
    return support_both(lower, upper)[0]


def label_out(boxes, face):
    """% of the cases on the outside of the layer that can show their label to the outside (None: no label)."""
    if face == "none" or not boxes:
        return None
    minx, maxx = min(b.x0 for b in boxes), max(b.x1 for b in boxes)
    miny, maxy = min(b.y0 for b in boxes), max(b.y1 for b in boxes)
    outer = good = 0
    for b in boxes:
        on_x = b.x0 - minx < EPS or maxx - b.x1 < EPS        # on the left or right side: faces with normal +-x
        on_y = b.y0 - miny < EPS or maxy - b.y1 < EPS        # on the front or back: faces with normal +-y
        if not (on_x or on_y):
            continue
        outer += 1
        # the length-side faces are parallel to the case length: normal +-y when rot 0, +-x when rot 90
        length_normal_y = b.rot == 0
        wants_y = length_normal_y if face == "length-side" else not length_normal_y
        if (wants_y and on_y) or (not wants_y and on_x):
            good += 1
    return round(100 * good / outer, 1) if outer else None


# --- place order and approach --------------------------------------------------------------------------

def _touch_left(b, o, g):           # o is directly left of b
    return abs(o.x1 + g - b.x0) <= g + EPS + 1 and min(b.y1, o.y1) - max(b.y0, o.y0) > EPS


def _touch_right(b, o, g):
    return abs(b.x1 + g - o.x0) <= g + EPS + 1 and min(b.y1, o.y1) - max(b.y0, o.y0) > EPS


def order_layer(boxes, lateral, g, first=None):
    """[(box, dx, dy, blocked)]: far cases first (the robot is in front, y < 0), left to right; the approach comes
    from the front and from the side away from placed neighbours, so each case slides into its place.
    first: box indices placed first in that order (a hand-set order); the rest follow by the rule."""
    first = list(first or [])
    chosen = set(first)
    rest = sorted((b for k, b in enumerate(boxes) if k not in chosen), key=lambda b: (-round(b.y1, 0), b.x0))
    todo = [boxes[k] for k in first] + rest
    index, out = _Index(_cell(boxes)), []
    m = g + lateral + EPS + 2
    for b in todo:
        near = list(index.near(b.x0 - m, b.y0 - m, b.x1 + m, b.y1 + m))
        left = any(_touch_left(b, o, g) for o in near)
        right = any(_touch_right(b, o, g) for o in near)
        dx = 0.0 if left and right else (-lateral if right and not left else lateral)
        dy = -lateral
        # only cases inside the area the approach sweeps over can be in the way
        sweep = Box(min(b.x0, b.x0 + dx), min(b.y0, b.y0 + dy), b.w + abs(dx), b.h + abs(dy), b.rot)
        risky = [o for o in near if sweep.overlap(o) > 1.0]
        blocked = any(b.moved(dx * t, dy * t).overlap(o) > 1.0 for t in (1.0, 0.75, 0.5, 0.25, 0.1) for o in risky)
        out.append((b, dx, dy, blocked))
        index.add(b)
    return out


# --- view -> pallet frame ------------------------------------------------------------------------------

def to_pallet(corner, F, D, x, y):
    return {"front-left": (x, y), "front-right": (y, F - x),
            "back-right": (F - x, D - y), "back-left": (D - y, x)}[corner]


def vec_to_pallet(corner, dx, dy):
    return {"front-left": (dx, dy), "front-right": (dy, -dx),
            "back-right": (-dx, -dy), "back-left": (-dy, dx)}[corner]


def rot_to_pallet(corner, rot):
    return float(rot if corner in ("front-left", "back-right") else (rot + 90) % 180)


# --- candidates ----------------------------------------------------------------------------------------

def _layer_count(i, per_layer):
    c, p, ss = i["case"], i["pallet"], i["stack"]["slipSheet"]
    by_height = 0
    z = 0.0
    while True:
        n = by_height + 1
        slip = ss["thickness"] if _slip_below(ss, n) else 0.0
        if z + slip + c["height"] > p["maxLoadHeight"] + 1e-6:
            break
        z += slip + c["height"]
        by_height = n
    by_weight = int(p["maxLoadWeight"] // (per_layer * c["weight"])) if c["weight"] > 0 else 10 ** 6
    return by_height, by_weight


def _slip_below(ss, layer):
    if ss["where"] == "bottom":
        return layer == 1
    if ss["where"] == "every":
        return (layer - 1) % ss["every"] == 0
    return False


def _view(i):
    """(F, D, ohF, ohD, gap, area bound per layer) in view coordinates."""
    p, c, f, r = i["pallet"], i["case"], i["fit"], i["robot"]
    if r["faces"] == "length":
        F, D, ohF, ohD = p["length"], p["width"], f["overhangLength"], f["overhangWidth"]
    else:
        F, D, ohF, ohD = p["width"], p["length"], f["overhangWidth"], f["overhangLength"]
    g = f["gap"]
    UF, UD = F + 2 * ohF, D + 2 * ohD
    if UF <= 0 or UD <= 0:
        raise ValueError("the margins leave no room on the pallet")
    bound = int(((UF + g) * (UD + g) + 1e-6) // ((c["length"] + g) * (c["width"] + g)))
    return F, D, ohF, ohD, g, bound


def generate(inputs: dict, compact: bool = False) -> dict:
    """{"inputs": normalized inputs, "candidates": [best first], "bound": area bound per layer}.

    compact: each candidate carries its two layer types once ("layerTypes") and the layers' heights ("layers")
    instead of every place of every layer ("layerList"); the UI expands it (www/app.js expand()). Saving always
    uses the full form.

    Two passes, so small cases (hundreds per layer) stay fast: every layout gets the cheap scores (count, layer B
    and stability, labels, an estimated path); only the best few get the full place order with the clear-path check.
    """
    i = normalize(inputs)
    c = i["case"]
    F, D, ohF, ohD, g, bound = _view(i)
    if bound > MAX_PER_LAYER:
        raise ValueError(f"up to {bound} cases per layer: this app handles at most {MAX_PER_LAYER}. "
                         f"Use a bigger case or a smaller pallet.")
    unique, seen = [], set()
    for cid, (kind, name, boxes) in layouts(c, F, D, ohF, ohD, g).items():
        key = tuple(sorted(b.key() for b in boxes))
        if key in seen:                          # e.g. a square case: "turned" is the same layout
            continue
        seen.add(key)
        unique.append((cid, kind, name, boxes))
    unique.sort(key=lambda u: (-len(u[3]), u[0]))  # the layouts with the most cases go on to scoring
    scored = [_score(i, cid, kind, name, boxes, F, D, g, bound) for cid, kind, name, boxes in unique[:SCORED]]
    if not scored:
        raise ValueError("the case does not fit on the pallet")
    goal = i["optimize"]["goal"]

    def rank(cd):
        s = cd["scores"]
        ok = (0 if cd.get("blocking") else 1, 0 if cd["weak"] else 1)
        stab = s["stability"] if s["stability"] is not None else 100
        lab = s["labelOut"] if s["labelOut"] is not None else 0
        path = s["pathPerCase"]
        return {"count": (ok, s["count"], stab, lab, -path),
                "stability": (ok, stab, s["count"], lab, -path),
                "label-out": (ok, lab, s["count"], stab, -path),
                "cycle-time": (ok, -path, s["count"], stab, lab)}[goal]
    scored.sort(key=rank, reverse=True)
    full = [_build(i, sc, F, D, ohF, ohD, g, bound) for sc in scored[:TOP]]
    full.sort(key=rank, reverse=True)
    top = full[:TOP]
    for cd in top:
        del cd["weak"]
    if compact:
        top = [compact_candidate(cd) for cd in top]
    return {"inputs": i, "candidates": top, "bound": bound}


def compact_candidate(cd: dict) -> dict:
    """The same candidate with each layer type once: places of type A and B (geometry, pallet x y c dx dy) and the
    layers (type, heights, slip sheet)."""
    out = {k: v for k, v in cd.items() if k != "layerList"}
    types = {}
    for layer in cd["layerList"]:
        if layer["type"] not in types:
            types[layer["type"]] = [{"p": p["p"], "i": p.get("i"), "rect": p["rect"], "rot": p["rot"], "approach": p["approach"],
                                     "blocked": p["blocked"],
                                     "xy": [p["array"][0], p["array"][1], p["array"][3], p["array"][4], p["array"][5]]}
                                    for p in layer["places"]]
    out["layerTypes"] = types
    out["layerMeta"] = [{k: layer[k] for k in ("index", "type", "zBase", "zTop", "slipSheet", "stability",
                                               "minSupport") if k in layer}
                        for layer in cd["layerList"]]
    return out


def _score(i, cid, kind, name, boxes_a, F, D, g, bound):
    """The cheap pass: layer count, layer B, stability, labels and an estimated path."""
    c, s, r, ap = i["case"], i["stack"], i["robot"], i["approach"]
    n = len(boxes_a)
    warnings = []
    by_height, by_weight = _layer_count(i, n)
    if s["layers"] == "max":
        layers = min(by_height, by_weight)
        if layers < 1:
            raise ValueError("not even one layer fits the load height and weight limits")
    else:
        layers = s["layers"]
        if layers > by_height:
            warnings.append(f"{layers} layers exceed the load height ({by_height} fit)")
        if layers > by_weight:
            warnings.append(f"{layers} layers exceed the load weight ({by_weight} fit)")
    options = ["rotate180", "mirror-x", "mirror-y", "none"] if s["layerB"] == "auto" else [s["layerB"]]
    best = None
    for how in options:
        boxes_b = transform_layer(boxes_a, how, F, D)
        if layers == 1:
            stab, low = None, None
        else:
            (s1, l1), (s2, l2) = support_both(boxes_a, boxes_b)
            stab, low = min(s1, s2), min(l1, l2)
        score = stab if stab is not None else 0
        if best is None or score > best[0] + 0.05:
            best = (score, how, boxes_b, stab, low)
    _, how_b, boxes_b, stab, low = best
    if low is not None and low < i["optimize"]["minSupport"]:
        warnings.append(f"a case rests on only {low:.0f} % of its base (minimum {i['optimize']['minSupport']:.0f} %)")
    pick = (F / 2, -r["pickDistance"])
    lat = ap["lateral"]
    est = sum(2 * (math.hypot(b.x0 + b.w / 2 + lat - pick[0], b.y0 + b.h / 2 - lat - pick[1]) + ap["up"]
                   + math.hypot(lat, lat)) for b in boxes_a) / n
    scores = {"count": n, "area": round(100 * n * c["length"] * c["width"] / (F * D), 1), "stability": stab,
              "minSupport": low, "labelOut": label_out(boxes_a, c["labelFace"]),
              "pathPerCase": round(est / 1000, 3), "optimal": n >= bound}
    return {"id": cid, "kind": kind, "name": name, "boxes_a": boxes_a, "boxes_b": boxes_b, "layerB": how_b,
            "layers": layers, "warnings": warnings, "scores": scores,
            "weak": low is not None and low < i["optimize"]["minSupport"]}


def _build(i, sc, F, D, ohF, ohD, g, bound):
    """The full pass for one scored layout: place order, approach, clear-path check, all places of all layers."""
    ap = i["approach"]
    boxes_a, boxes_b, how_b, layers = sc["boxes_a"], sc["boxes_b"], sc["layerB"], sc["layers"]
    orders = {"A": order_layer(boxes_a, ap["lateral"], g)}       # each layer type is ordered once
    orders["B"] = orders["A"] if how_b == "none" else order_layer(boxes_b, ap["lateral"], g)
    types = ["A" if how_b == "none" or L % 2 == 1 else "B" for L in range(1, layers + 1)]
    index_of = {"A": {id(b): k for k, b in enumerate(boxes_a)}, "B": {id(b): k for k, b in enumerate(boxes_b)}}
    layer_list, total, path, blocked_total, height = _assemble(i, F, D, [(t, orders[t], index_of[t]) for t in types])
    warnings = list(sc["warnings"])
    if blocked_total:
        warnings.append(f"{blocked_total} approach path(s) cross a case already placed")
    scores = dict(sc["scores"], pathPerCase=round(path / max(total, 1) / 1000, 3))
    return {"id": sc["id"], "kind": sc["kind"], "name": sc["name"], "perLayer": len(boxes_a), "layers": layers,
            "total": total, "layerB": how_b, "scores": scores, "warnings": warnings,
            "blocking": blocked_total > 0,
            "view": {"front": F, "depth": D, "overhangFront": ohF, "overhangDepth": ohD, "origin": i["robot"]["origin"],
                     "height": height},
            "layerList": layer_list, "weak": sc["weak"]}


def _assemble(i, F, D, layers):
    """layers: [(type, ordered [(box, dx, dy, blocked)], {id(box): index in its layer})] from the bottom up ->
    (layer list with every place, number of places, path in mm, blocked paths, stack height)."""
    c, ss, r, ap = i["case"], i["stack"]["slipSheet"], i["robot"], i["approach"]
    pick = (F / 2, -r["pickDistance"])
    corner = r["origin"]
    layer_list, num, path, blocked_total = [], 0, 0.0, 0
    z = 0.0
    for L, (typ, order, index_of) in enumerate(layers, start=1):
        slip = _slip_below(ss, L)
        z += (ss["thickness"] if slip else 0.0)
        z_base, z_top = z, z + c["height"]
        z = z_top
        places = []
        for k, (b, dx, dy, blocked) in enumerate(order, start=1):
            cx, cy = b.x0 + b.w / 2, b.y0 + b.h / 2
            X, Y = to_pallet(corner, F, D, cx, cy)
            DX, DY = vec_to_pallet(corner, dx, dy)
            num += 1
            arr = [round(X, 3), round(Y, 3), round(z_top, 3), rot_to_pallet(corner, b.rot), round(DX, 3),
                   round(DY, 3), ap["up"], float(L), float(k), float(num), 1.0 if slip and k == 1 else 0.0, 0.0,
                   0.0, 0.0]
            places.append({"n": num, "p": k, "i": index_of[id(b)], "rect": [round(b.x0, 2), round(b.y0, 2), b.w, b.h],
                           "rot": b.rot, "approach": [dx, dy, ap["up"]], "blocked": blocked, "array": arr})
            blocked_total += 1 if blocked else 0
            path += 2 * (math.hypot(cx + dx - pick[0], cy + dy - pick[1]) + ap["up"] + math.hypot(dx, dy))
        layer_list.append({"index": L, "type": typ, "zBase": round(z_base, 3), "zTop": round(z_top, 3),
                           "slipSheet": slip, "places": places})
    return layer_list, num, path, blocked_total, round(z, 3)


# --- hand-built layouts --------------------------------------------------------------------------------
#
# layout = {"layers": [layer, ...]} from the bottom up, in view coordinates; each layer is one of
#   {"source": "own", "boxes": [[x0, y0, rot], ...], "order": [box index, ...] or null}
#   {"source": "copy" | "rotate180" | "mirror-x" | "mirror-y", "of": <an earlier layer, 1-based>}
# A copy keeps its source's place order; a turned or mirrored layer is ordered by the rule. "order" may name only
# the first cases; the rest follow by the rule.

SOURCES = ("own", "copy", "rotate180", "mirror-x", "mirror-y")
MAX_LAYERS = 100


def normalize_layout(layout) -> list:
    if not isinstance(layout, dict) or not isinstance(layout.get("layers"), list):
        raise ValueError('layout must be {"layers": [...]}')
    layers = layout["layers"]
    if not 1 <= len(layers) <= MAX_LAYERS:
        raise ValueError(f"layout: 1 to {MAX_LAYERS} layers")
    out = []
    for n, L in enumerate(layers, start=1):
        where = f"layout layer {n}: "
        if not isinstance(L, dict) or L.get("source") not in SOURCES:
            raise ValueError(where + "source must be one of: " + ", ".join(SOURCES))
        if L["source"] != "own":
            of = L.get("of")
            if isinstance(of, bool) or not isinstance(of, int) or not 1 <= of < n:
                raise ValueError(where + '"of" must be an earlier layer')
            out.append({"source": L["source"], "of": of})
            continue
        boxes = L.get("boxes")
        if not isinstance(boxes, list) or len(boxes) > MAX_PER_LAYER:
            raise ValueError(where + f"boxes: a list of at most {MAX_PER_LAYER} cases")
        clean = []
        for b in boxes:
            if (not isinstance(b, (list, tuple)) or len(b) != 3 or b[2] not in (0, 90)
                    or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                               and -10000 <= v <= 10000 for v in b[:2])):
                raise ValueError(where + "each case is [x0, y0, rot] with rot 0 or 90")
            clean.append([round(float(b[0]), 2), round(float(b[1]), 2), int(b[2])])
        order = L.get("order")
        if order is not None:
            if (not isinstance(order, list) or len(set(order)) != len(order)
                    or not all(isinstance(k, int) and not isinstance(k, bool) and 0 <= k < len(clean) for k in order)):
                raise ValueError(where + "order: distinct case indices")
            order = order or None
        out.append({"source": "own", "boxes": clean, "order": order})
    return out


def _check_layer(boxes, F, D, ohF, ohD):
    """(indices of overlapping cases, indices of cases outside the allowed area)."""
    over, outside = set(), []
    index, pos = _Index(_cell(boxes)), {}
    for k, b in enumerate(boxes):
        if (b.x0 < -ohF - EPS or b.x1 > F + ohF + EPS or b.y0 < -ohD - EPS or b.y1 > D + ohD + EPS):
            outside.append(k)
        for o in index.near(b.x0, b.y0, b.x1, b.y1):
            if b.overlap(o) > 1.0:
                over.update((k, pos[id(o)]))
        pos[id(b)] = k
        index.add(b)
    return sorted(over), outside


def evaluate(inputs: dict, layout: dict, compact: bool = False) -> dict:
    """A hand-built layout -> {"inputs", "layout", "candidate", "issues"}: the candidate has the same form as a
    generated one (kind "manual"); issues: per layer {"overlap": [box index], "outside": [box index]}."""
    i = normalize(inputs)
    lay = normalize_layout(layout)
    c, ap, opt, p = i["case"], i["approach"], i["optimize"], i["pallet"]
    F, D, ohF, ohD, g, bound = _view(i)
    resolved, orders = [], []          # per layer: boxes; (order, index map) shared by copies
    for n, L in enumerate(lay, start=1):
        if L["source"] == "own":
            boxes = []
            for x0, y0, rot in L["boxes"]:
                w, h = _dims(c, rot)
                boxes.append(Box(x0, y0, w, h, rot))
            order = order_layer(boxes, ap["lateral"], g, L["order"])
        elif L["source"] == "copy":
            boxes = resolved[L["of"] - 1]
            order = orders[L["of"] - 1][0]
        else:
            boxes = transform_layer(resolved[L["of"] - 1], L["source"], F, D)
            order = order_layer(boxes, ap["lateral"], g)
        resolved.append(boxes)
        orders.append((order, {id(b): k for k, b in enumerate(boxes)}))
    # types: layers with the same boxes (copies) share one type, named after the layer they come from
    types = []
    for n, L in enumerate(lay, start=1):
        types.append(types[L["of"] - 1] if L["source"] == "copy" else f"L{n}")
    layer_list, total, path, blocked_total, height = _assemble(
        i, F, D, [(types[k], orders[k][0], orders[k][1]) for k in range(len(lay))])
    warnings, issues = [], []
    checked = {}
    for n, boxes in enumerate(resolved, start=1):
        key = id(boxes)
        copy = key in checked                       # a copy: its source's warnings stand for it
        if not copy:
            checked[key] = _check_layer(boxes, F, D, ohF, ohD)
        over, outside = checked[key]
        issues.append({"overlap": over, "outside": outside})
        if copy:
            continue
        also = " (and its copies)" if sum(1 for b in resolved if b is boxes) > 1 else ""
        if not boxes:
            warnings.append(f"layer {n}{also} is empty")
        if over:
            warnings.append(f"layer {n}{also}: {len(over)} cases overlap")
        if outside:
            warnings.append(f"layer {n}{also}: {len(outside)} case(s) outside the allowed area")
    stab = low = None
    for n in range(2, len(resolved) + 1):
        upper, lower = resolved[n - 1], resolved[n - 2]
        if not upper:
            continue
        if not lower:
            s, lw = 0.0, 0.0
        else:
            s, lw = support(upper, lower)
        layer_list[n - 1]["stability"], layer_list[n - 1]["minSupport"] = s, lw
        stab = s if stab is None else min(stab, s)
        low = lw if low is None else min(low, lw)
        if lw < opt["minSupport"]:
            warnings.append(f"layer {n}: a case rests on only {lw:.0f} % of its base (minimum {opt['minSupport']:.0f} %)")
    if height > p["maxLoadHeight"] + 1e-6:
        warnings.append(f"the stack is {height:.0f} mm high: more than the load height ({p['maxLoadHeight']:.0f} mm)")
    if total * c["weight"] > p["maxLoadWeight"] + 1e-6:
        warnings.append(f"{total * c['weight']:.0f} kg: more than the load weight ({p['maxLoadWeight']:.0f} kg)")
    if blocked_total:
        warnings.append(f"{blocked_total} approach path(s) cross a case already placed")
    counts = [len(b) for b in resolved]
    labels = [v for v in (label_out(b, c["labelFace"]) for b in resolved if b) if v is not None]
    most = max(counts)
    scores = {"count": most, "area": round(100 * most * c["length"] * c["width"] / (F * D), 1), "stability": stab,
              "minSupport": low, "labelOut": min(labels) if labels else None,
              "pathPerCase": round(path / max(total, 1) / 1000, 3), "optimal": most >= bound}
    cand = {"id": "manual", "kind": "manual", "name": "Built by hand",
            "perLayer": counts[0] if len(set(counts)) == 1 else None, "layers": len(lay), "total": total,
            "layerB": "manual", "scores": scores, "warnings": warnings, "blocking": blocked_total > 0,
            "view": {"front": F, "depth": D, "overhangFront": ohF, "overhangDepth": ohD, "origin": i["robot"]["origin"],
                     "height": height},
            "layerList": layer_list}
    return {"inputs": i, "layout": {"layers": lay}, "candidate": compact_candidate(cand) if compact else cand,
            "issues": issues, "bound": bound}


def save_problems(result) -> list:
    """Why a hand-built layout can't be saved ([] = it can)."""
    out = []
    for n, (L, iss) in enumerate(zip(result["candidate"]["layerList"], result["issues"]), start=1):
        if not L["places"]:
            out.append(f"layer {n} is empty")
        if iss["overlap"]:
            out.append(f"layer {n}: cases overlap")
    return out


def place_table(candidate) -> list:
    """[[place array, ...] per layer]: what the Data Layer serves for a saved version."""
    return [[p["array"] for p in layer["places"]] for layer in candidate["layerList"]]
