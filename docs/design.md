# palletizer: design spec (draft, 2026-11-05)

A ctrlX CORE app that computes pallet patterns and serves the place positions on the Data Layer.
The user sets up the pallet and the case, the app proposes optimized layer patterns, the user picks
and saves one, and the PLC, motion-sequencer or an export reads the positions by layer and case
index.

Status: **for review**. No code yet. This file moves to `palletizer/docs/design.md` when the app is
created with `ctrlx-baseline/tools/new_app.py`.


> **Built 2026-11-05 (0.2.0, UI first):** the UI, the pattern library and the Data Layer nodes run on a *simple*
> generator (`app/generator.py`: block and two-block patterns, layer B choice, place order, approach, scores).
> Differences from the text below, decided while building:
> - The robot always stands at the pallet's **front**. `robot.faces` (`length`/`width`) says which pallet side
>   that is; `robot.side` is gone. The cycle estimate uses `robot.pickDistance` (from the front edge) instead
>   of a pick point.
> - The pallet frame is right-handed with Z up, so **the origin corner fixes the X direction**: front-left X to
>   the right, front-right X away from the robot, back-right X to the left, back-left X towards the robot.
> - Overhang is per pallet direction: `fit.overhangLength`, `fit.overhangWidth`.
> - Slip sheets: `none`, `bottom`, or `every` n layers starting at the bottom.
> - One sidebar entry with **Editor** and **Patterns** tabs (`/palletizer/patterns` opens the second tab).
> - The reference frame inputs are stored with the pattern but not applied yet: positions are in the pallet frame.
> - Upper bound: the area bound only; the Barnes bound comes with the optimizer.
>
> **0.3.0 (2026-11-05): hand-built layouts.** "Edit by hand" on any candidate or saved version, or "Blank layout".
> Cases are dragged from a tray (along / turned), moved, turned (R), removed (Del) and nudged (arrow keys); snapping
> is selectable (edges + grid, grid, edges, off; grid step in mm), edges = pallet, overhang limit, neighbours (with
> the gap) and the layer below. Every layer can be built on its own; a layer is `own`, a `copy` of an earlier one
> (same cases and order), or `rotate180` / `mirror-x` / `mirror-y` of an earlier one (automatic order). The place
> order is automatic and can be set by clicking (the clicked cases first, the rest by the rule; reset when a case is
> added or removed). Each change is checked by `POST /evaluate` (`app/generator.py evaluate()`): places, approach,
> clear path, stability of each layer on the one below, warnings. Saving (`POST /patterns/<id>` with `layout`)
> evaluates again and refuses empty layers and overlapping cases; the version file keeps the `layout`, so it
> reopens for editing and imports from JSON. Data Layer paths and the place array are unchanged.

---

## 1. Scope

**Version 1**
- One case size per pallet.
- Case rotation 0° or 90°.
- Single-case picks (gripper not decided yet).
- Optimizer for cases per layer, stability, label facing out and cycle time; the goal is a setting.
- Layer stack: alternating A/B layers and slip sheets.
- Place order and approach offset for each case.
- Pattern library with saved versions that never change, and one active pattern.
- 2D UI: setup, candidates, layer view, place-order playback, Data Layer panel.
- Data Layer: one read per case, addressed by layer and case index (wildcard provider).
- Export and import as JSON, export as CSV.

**Later** (designed for, not built)
- 3D stack view (three.js, bundled).
- ~~Drag editing of cases~~ (0.3.0).
- Multi-pick and zoned grippers.
- Mixed case sizes.
- Robot reach and gripper overlays.
- motion-sequencer pack ("Place next case").
- CODESYS example function block.
- Robot frame handling.

## 2. Identity (baseline §1)

| Item | Value |
|---|---|
| Snap name, folder | `palletizer` |
| Sidebar title | Palletizer |
| URL | `/palletizer` |
| Data Layer root | `palletizer/` |
| App data | `<active configuration>/palletizer/` |
| Development | `PALLETIZER_FAKE=1 python3 -m app.main` |

Created with `new_app.py` on baseline 1.0.0. This is a new app, so the framework layout is used from
the start.

## 3. Coordinates and units

- **Pallet frame.** The origin is at one corner of the pallet's top surface. **Each pattern chooses
  the corner** (`origin`: `front-left`, `front-right`, `back-left`, `back-right`, as seen from the
  robot side) and whether X runs along the pallet length or the width. Z points up. The default is
  `front-left`, with X along the length.
- **Units.** Millimetres and degrees, everywhere: nodes, REST and files.
- **Place position:** the centre of the case's **top face** in the pallet frame, which is where a
  vacuum gripper touches the case.
  - `z` is the top of the case: layer base + case height. Slip sheets below the layer are included.
  - `c` is the rotation about Z: 0 means the case length lies along X, 90 means along Y.
- **Approach offset:** the vector `(dx, dy, dz)` in mm, from the place position to the approach
  point.
  - The robot moves to `place + offset`, then straight down and sideways to `place`.
  - The sideways part points away from the cases already placed, so the case slides into its
    corner. The defaults are 20 mm sideways and 50 mm up; both are settings.
- **Reference frame (selectable per pattern).** The positions can be given in any frame. A pattern's
  `reference` says which frame, and where the pallet sits in it:
  ```json
  "reference": {
    "frame":  "pcs",                 // "pallet" | "mcs" | "pcs"
    "pcsSet": "Pallet1",             // when frame = "pcs": a set in motion/cfg/coord-systems/pcs/sets
    "offset": {"x": 0, "y": 0, "z": 0, "a": 0, "b": 0, "c": 0},   // pallet origin in that frame
    "output": {"frame": "pcs", "pcsSet": "Cell"}   // "pallet" | "mcs" | "pcs" + any set
  }
  ```
  - **Input (`frame`, `pcsSet`, `offset`):** where the pallet is.
  - **Output (`output`):** the frame the published numbers are in. It can be any frame, including a
    different PCS set from the input. The conversion is pallet → (offset) → input frame → MCS →
    output frame. The output step is the inverse of the output set; nothing is converted when input
    and output are the same frame.
  - `pallet`: plain pallet coordinates, no offset. The consumer does any conversion.
  - `mcs`: absolute positions in the machine coordinate system. `offset` places the pallet origin in
    the MCS.
  - `pcs`: positions relative to a MOTION PCS set. `offset` places the pallet origin inside that
    set, for example when one PCS taught on a fixture holds two pallet positions.
  - **Output in the input frame** (for example input and output both `Pallet1`): the app adds only
    the offset. The robot moves in that PCS, so MOTION applies the set itself, and a re-taught set
    takes effect at once without the app.
  - **Any other output** (MCS, or another PCS set): the app reads the PCS sets involved from MOTION
    at run time (`offset-xyz`, `orientation`, following `relative-to-pcs` chains) and calculates.
  - **The pattern never changes, only the frame data does.** The saved version holds the
    pallet-frame positions and the reference. The output values are calculated on each read.
  - **Risk when the output differs from the input:** if a PCS set involved is changed during a
    pallet, the remaining cases come out in the new place. That is usually what a re-teach is meant
    to do, but it is a change in the middle of a pallet. Output in the input frame avoids the
    question, because MOTION applies the set. Recommended default: output = input frame.
  - The app re-reads the PCS set every second or so, rather than on every place read. It reports in
    `status` which set values it is using and when it read them.
  - Orientation: the pallet frame's C rotation adds to the case's `c`. A tilted reference (A/B not
    0) turns the approach vector too. Version 1 allows A/B and applies them to the full position and
    the approach, but the UI draws the pallet frame only.

## 4. Pattern inputs

```json
{
  "pallet":  {"length": 1200, "width": 800, "deckHeight": 144, "maxLoadHeight": 1600, "maxLoadWeight": 1000},
  "case":    {"length": 400, "width": 300, "height": 250, "weight": 12.5, "labelFace": "length-side"},
  "fit":     {"overhang": {"x": 0, "y": 0}, "gap": 2},
  "stack":   {"layers": 6, "layerB": "auto", "slipSheet": {"where": "bottom", "every": 0, "thickness": 2}},
  "robot":   {"side": "-y", "pick": {"x": 600, "y": -900}},
  "approach":{"lateral": 20, "up": 50},
  "optimize":{"goal": "count", "minSupport": 70, "timeBudgetMs": 2000}
}
```

- `overhang`: the most a case may stick out past the pallet edge, per axis, in mm. A negative value
  is a margin inside the edge instead.
- `labelFace`: `none`, `length-side` or `width-side`.
- `layers`: either the number of layers, or `"max"` to stack as high as `maxLoadHeight` and
  `maxLoadWeight` allow.
- `layerB`: how the second layer type is made.
  - `auto`: the app picks the variant that interlocks best.
  - `same`, `rotate180`, `mirror-x`, `mirror-y`: that transform of layer A.
  - `none`: every layer the same.
- `robot.side`: the pallet side the robot stands on. The place order works from the far side
  towards the robot.
- `robot.pick`: the pick point in the pallet frame. It's only used for the cycle-time estimate.
- `optimize.goal`: `count`, `stability`, `label-out` or `cycle-time`. See §5.

## 5. Optimizer

**Layer candidates (identical rectangles, 0°/90°)**
1. Block patterns: all cases in one orientation. Both orientations are tried.
2. Two-block patterns: the pallet is split into two regions with different orientations.
3. Five-block patterns: the pinwheel-type arrangement, which often fits one or two more cases on
   awkward size ratios.
4. Recursive partition (G4-type method, by Birgin, Lobato and Morabito): added only if the tests
   show that 1–3 miss the best count on known cases.

Every candidate is compared with an upper bound: the area bound and the Barnes bound. The UI shows
"optimal" when a candidate reaches the bound.

**Scores per candidate** (shown on the cards)
| Score | Definition |
|---|---|
| Cases per layer, area used % | count and area used |
| Stability % | Layers 2 and up: the average share of each case's bottom that rests on cases below, with a penalty for cases that sit on only one case (column stacking). Any case under `minSupport` makes the candidate invalid. |
| Label out | Cases whose label face is on the pallet perimeter ÷ perimeter cases |
| Centre of gravity | Offset of the layer's centre of gravity from the pallet centre, in mm |
| Cycle time | Total travel pick → approach → place over the whole pallet, as a distance-based estimate |

**The goal setting:** the chosen goal ranks the candidates first, and the other scores break ties.
`count` is the default. The other goals still show the count, so the user sees the cost, for
example "stability: 92 %, 7 cases instead of 8". The top 5 candidates are returned. Generating stops
at `timeBudgetMs` with the best found so far. The budget should be ample for these methods, even on
an X3; that will be measured.

**Place order and approach** (per layer)
- Greedy: start in the corner farthest from `robot.side`. Each next case is the reachable case with
  the most neighbours already placed.
- The approach offset points away from those placed neighbours.
- **Clear-path check:** the case footprint moving from the approach point to the place position must
  not cross a case already placed whose height overlaps. If no order passes, the candidate is marked
  with a warning.

The saved version stores the **computed positions, not only the inputs**. An app update with a
better optimizer never changes a version that is already saved.

## 6. Pattern library (app data, baseline §7)

```
<active configuration>/palletizer/
  settings.json              approach defaults, UI preferences
  active.json                {"pattern": "case-a/v3"}
  patterns/<id>/v<n>.json    inputs + chosen candidate + computed places; never changed after saving
  patterns/<id>/draft.json   unsaved edits (optional)
```

- `<id>`: lowercase letters, digits and hyphens. The display name is a separate field.
- **Save** writes `v<n+1>`; earlier versions stay. **Activate** writes `active.json`.
- **Delete** of a version is allowed, except for the active one. The UI warns that a pallet in
  progress may still be using it: the app can't know that, because the apps stay disconnected.
- Files are written atomically and reloaded when replaced from outside (Manage app data, a loaded
  configuration or a backup).

## 7. Data Layer nodes

All are read-only except `active/pattern`. Indexes are **1-based**: layer 1 is the bottom layer, and place 1 is the
first case placed.

| Node | Type | Content |
|---|---|---|
| `palletizer/format` | int64 | Layout version of the place array (1). New fields are only ever appended. |
| `palletizer/active/pattern` | string, **writable** | `case-a/v3`. Read once at the start of a pallet and keep it. Writing `case-a` selects that pattern's newest version; writing `case-a/v3` selects that exact version. An unknown pattern gives `DL_INVALID_VALUE`. The choice is saved to `active.json`, the same as activating in the UI. |
| `palletizer/status` | string (JSON) | App state, pattern count, last error |
| `palletizer/patterns` | browse | Pattern ids |
| `palletizer/patterns/<id>` | browse | Versions (`v1`, `v2`, …) |
| `…/<id>/<ver>/info` | string (JSON) | Name, pallet, case, scores, created time |
| `…/<id>/<ver>/layer-count` | int64 | |
| `…/<id>/<ver>/place-count` | int64 | Total cases on the pallet |
| `…/<id>/<ver>/layer/<l>/place-count` | int64 | Cases in layer `l` |
| `…/<id>/<ver>/layer/<l>/place/<p>` | array-of-float64 | Place array, addressed by layer and case |
| `…/<id>/<ver>/place/<n>` | array-of-float64 | The same array, addressed by one running number 1…place-count |
| `…/<id>/<ver>/frame` | string (JSON) | The reference (§3), plus the PCS set values in use and when they were read |
| `…/<id>/<ver>/in/<frame>/place/<n>` and `…/in/<frame>/layer/<l>/place/<p>` | array-of-float64 | The same array in a frame the reader names, overriding the pattern's output frame: `in/pallet`, `in/mcs`, `in/pcs/<set>` |
| `…/<id>/<ver>/in/pcs` | browse | The PCS sets MOTION has now (`motion/state/coord-systems/pcs/sets-list`) |

**Frames named in the path**
- The pattern's output frame (the UI dropdown, saved with the version) is the default. The `in/<frame>/…`
  form lets any reader choose another frame, with no new version and no effect on other readers.
- A PCS set is looked up in `motion/cfg/coord-systems/pcs/sets/<name>` when it is first asked for,
  then cached and re-read about every second. A set added in MOTION works at once, with no restart
  or new version.
- A set that has been deleted or renamed, or doesn't exist, makes the read fail (`DL_INVALID_ADDRESS`), and
  `status` names it. The app never falls back to another frame.
- To check on the device: which characters PCS set names allow. Any character that isn't allowed in
  a path segment (`/`) gets escaped.
- PLC example: `'palletizer/patterns/' + sPattern + '/in/pcs/' + sFrame + '/place/' + INT_TO_STRING(n)`.

The running-number form lets the PLC keep a single counter. Both forms return the same array.

**Place array (format 1)**
| Index | Field | Unit |
|---|---|---|
| 0, 1, 2 | x, y, z (top-face centre) in the output frame | mm |
| 3 | c in the output frame | deg |
| 4, 5, 6 | approach offset dx, dy, dz | mm |
| 7 | layer | 1… |
| 8 | place in layer | 1… |
| 9 | running number | 1… |
| 10 | slip sheet before this case (1 = put one down first) | 0/1 |
| 11 | pick group (0 = single pick) | |
| 12, 13 | a, b of the output frame (0 unless the reference is tilted) | deg |

**Implementation**
- The fixed nodes (`format`, `active/pattern`, `status`) use the framework `NodeRegistry`.
- The `palletizer/patterns/**` branch is **one wildcard registration** in the app's
  `app/provider.py`. It answers browse, metadata and read from the loaded pattern versions, and
  unknown addresses get `DL_INVALID_ADDRESS`.
- No nodes are created per case. A save or activate swaps one table in memory.
- Subscriptions to the wildcard branch aren't supported in version 1; the consumers read.
- The framework has no wildcard helper yet. It stays in the app until it has proved itself, then
  goes to the reviewer as a baseline proposal (§11).
- **Checked 2026-11-05 in `smtest` with the real library 3.5.2 (local broker), all passed**
  (`tests/integration/wildcard_check.py`, run by `dl_container.sh check`):
  - fixed nodes and a `palletizer/patterns/**` registration side by side; browse of `palletizer`
    lists both
  - browse at every level, metadata (Folder / int64 / array-of-float64), unknown addresses →
    `DL_INVALID_ADDRESS`, write → `DL_PERMISSION_DENIED`
  - a table swap shows on the next read; 0.64 ms per read; 4 clients × 200 reads in parallel with no
    wrong answers
  - Not checked yet (needs the device): REST reads, PLC reads, and timing on a real core.
- What was to be checked:
  - fixed nodes and a `**` registration side by side under one root
  - browse at each level
  - metadata types
  - array-of-float64 over REST

**Consumer pattern (PLC, sequencer)**
1. At the start of a pallet: read `active/pattern` → `case-a/v3`, then read `place-count`.
2. For each case `n`: read `palletizer/patterns/case-a/v3/place/<n>`, move to approach, then to
   place.
3. A pattern change during the pallet has no effect, because v3 never changes. The next pallet reads
   the active pattern again.

## 8. REST API (`/palletizer/api/v1`)

| Route | Purpose |
|---|---|
| `POST /generate` | inputs → ranked candidates with places and scores (not saved) |
| `GET /patterns` | list: ids, names, versions, active |
| `GET /patterns/<id>` | versions of one pattern |
| `GET /patterns/<id>/<ver>` | full version file |
| `POST /patterns/<id>` | save inputs + chosen candidate as a new version |
| `POST /patterns/<id>/<ver>/activate` | make it the active pattern |
| `DELETE /patterns/<id>/<ver>` | delete a version that isn't active |
| `GET /patterns/<id>/<ver>/export?format=json\|csv` | download |
| `POST /import` | upload a JSON export; it becomes a new version |
| `GET/PUT /settings` | defaults |

## 9. UI (2D, ctrlX OS look, baseline tokens)

Two sidebar entries: **Patterns** (`/palletizer`) and **Editor** (`/palletizer/editor`).

```
Editor
+-----------------------------+--------------------------------------------------+
| Setup                       |  Candidates                                      |
|  Pallet  [EUR 1200x800 v]   |  +--------+ +--------+ +--------+ +--------+     |
|  Case    L 400 W 300 H 250  |  | ▭▭▭▭  | | ▭▯▯▭  | | ...    | | ...    |     |
|          kg 12.5 label [v]  |  | 8/layer| | 8/layer| |        | |        |     |
|  Overhang x 0  y 0  gap 2   |  | stab 61| | stab 94| |        | |        |     |
|  Layers  [6] / max          |  +--------+ +--------+ +--------+ +--------+     |
|  Layer B [auto v]           |--------------------------------------------------|
|  Robot side [-Y v]          |
|  Origin [front-left v]      |
|  Frame [PCS v] set [Pallet1]|
|   offset x y z a b c        |
|  Output [same as input v]   |  Layer view            layer [◀ 2 / 6 ▶]  A|B    |
|  Goal  (•)count ( )stab     |  +--------------------------------------------+  |
|        ( )label ( )cycle    |  |  ┌──┬──┬──┐┌────┐                         |  |
|  [Generate]                 |  |  │ 1│ 2│ 3││ 4  │   hover: #6  x 650 y 200 |  |
|                             |  |  └──┴──┴──┘└────┘   z 644 c 90  appr ...   |  |
|                             |  +--------------------------------------------+  |
|                             |  [▶ play order] [⏸] speed [1x]                   |
|                             |  Data Layer: palletizer/patterns/case-a/v3/... ⧉  |
|                             |  [Save as new version]  [Activate]               |
+-----------------------------+--------------------------------------------------+
```

- **Layer view (SVG, to scale):**
  - pallet outline with the overhang limit
  - cases with their place numbers and label sides
  - the approach arrow on hover
  - warnings in the theme's `--warn`/`--err` colours: overhang, support under the minimum, a blocked
    approach
- **Playback:** lights the cases in place order, layer by layer, with slip sheets shown as a band
  between layers.
- **Patterns page:** a table of ids with versions, the active one marked, and activate, copy,
  export, import and delete actions.
- **Data Layer panel:** the node paths of the selected version, the array layout from §7, and copy
  buttons.
- The 2D view and a later 3D view draw from the same pattern data.

## 10. Tests (baseline §9)

- **Optimizer unit tests:**
  - no overlaps; within the pallet plus overhang
  - support at least `minSupport`; clear approach paths; a valid place order
  - layer and weight limits hold
- **Known answers:**
  - EUR 1200×800: 400×300 → 8 per layer, 300×200 → 16
  - a few published cases where the five-block pattern beats block patterns (taken from the
    literature during the build)
- **Provider unit tests** against the fake: wildcard browse, read, metadata, unknown address,
  versions that don't change.
- **Frame tests:**
  - every origin corner
  - MCS and PCS offsets, including tilted A/B and a `relative-to-pcs` chain
  - known points checked by hand
  - the fake supplies `motion/cfg/coord-systems/pcs/sets/*`
- **Writable `active/pattern`:** a pattern id alone, an exact version, an unknown pattern, and the
  write is saved to `active.json`.
- **Real library** (`dl_container.sh check palletizer`): the wildcard checks from §7.
- **On the device:** read a real PCS set on the COREvirtual, change it, and see when the MCS output
  follows.
- **UI check** with screenshots: setup → generate → select → playback → save → activate.
- **On the device:** read latency of one place node from the PLC and over REST, and generate time on
  the target hardware.

## 11. Build and delivery

- Built with `ctrlx-baseline/tools/build.sh <arch>` for the architecture you name. Before choosing,
  check `system/typeplate` (.22 is an X3, arm64, at the moment).
- Order of work, one commit per verified step:
  1. Wildcard spike in `smtest`.
  2. Optimizer and tests.
  3. Library and REST.
  4. Provider.
  5. UI.
  6. Build.

## 12. Open points

Decided 2026-11-05:
- **P1 Origin:** a corner, chosen per pattern (default front-left, X along the length).
- **P2 Reference point:** the top-face centre of the case.
- **P4 PLC switching:** yes, `active/pattern` is writable.
- **P5 Frames:** the input frame is selectable per pattern (pallet, MCS + offset, or a MOTION PCS
  set + offset, read at run time). The output can be **any** frame: pallet, MCS or any PCS set
  (§3). The pattern stores the default output frame, and a reader can name another one in the path
  (`…/in/pcs/<set>/place/<n>`, §7). New PCS sets are picked up at run time.

Still open (proposed defaults in brackets):
- **P3 Indexes** [1-based]
- **P6 Rotations** [0/90° only in version 1]
- **P7 Pallet presets** [EUR 1200×800, EUR half 800×600, US 48×40 in (1219×1016), custom]
- **P8 Default output** [same as the input frame: MOTION applies the set]
- **P9 Recipe numbers** [none: the PLC writes the pattern id. A number per pattern could be added
  if PLC recipes need it.]
- **P10 PCS refresh** [read the set every 1 s; check on the device how a set change shows up]
