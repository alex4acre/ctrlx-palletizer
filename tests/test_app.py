# SPDX-License-Identifier: MIT

"""Unit tests against the simulated ctrlX (no Data Layer library needed):  python3 -m unittest -q
(tests/framework/ tests the framework copy the app ships)."""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

import app
from app import generator, web
from app.core import Core
from app.fake import FakeBus
from app.framework.web import TcpServer
from app.library import Library, NotFound, slug, to_csv
from app.patterns import Patterns
from app.tree import Branch, Leaf

BASE = "/" + app.NAME


def boxes_of(layer):
    return [generator.Box(*p["rect"][:4], p["rot"]) for p in layer["places"]]


class GeneratorTest(unittest.TestCase):

    def gen(self, **parts):
        return generator.generate(parts)

    def test_known_counts_on_eur(self):
        for case, want in (((400, 300), 8), ((300, 200), 16), ((600, 400), 4), ((370, 240), 10)):
            r = self.gen(case={"length": case[0], "width": case[1]})
            self.assertEqual(r["candidates"][0]["perLayer"], want, case)

    def test_every_candidate_is_valid(self):
        for case in ((400, 300), (370, 240), (500, 325), (290, 190), (333, 211)):
            for faces in ("length", "width"):
                for oh, gap in ((0, 0), (25, 0), (-20, 5)):
                    r = self.gen(case={"length": case[0], "width": case[1]}, robot={"faces": faces},
                                 fit={"overhangLength": oh, "overhangWidth": oh, "gap": gap})
                    for c in r["candidates"]:
                        v = c["view"]
                        for layer in c["layerList"]:
                            boxes = boxes_of(layer)
                            for i, b in enumerate(boxes):
                                self.assertGreaterEqual(b.x0, -v["overhangFront"] - 1e-6)
                                self.assertLessEqual(b.x1, v["front"] + v["overhangFront"] + 1e-6)
                                self.assertGreaterEqual(b.y0, -v["overhangDepth"] - 1e-6)
                                self.assertLessEqual(b.y1, v["depth"] + v["overhangDepth"] + 1e-6)
                                for o in boxes[i + 1:]:
                                    self.assertEqual(b.overlap(o), 0.0, (case, c["id"]))
                                    if gap:
                                        far_x = b.x1 + gap <= o.x0 + 1e-6 or o.x1 + gap <= b.x0 + 1e-6
                                        far_y = b.y1 + gap <= o.y0 + 1e-6 or o.y1 + gap <= b.y0 + 1e-6
                                        self.assertTrue(far_x or far_y, "gap kept")
                            self.assertEqual([p["n"] for p in layer["places"]],
                                             sorted(p["n"] for p in layer["places"]))
                        self.assertEqual([p["n"] for L in c["layerList"] for p in L["places"]],
                                         list(range(1, c["total"] + 1)))

    def test_place_order_far_side_first_and_no_blocked_paths(self):
        r = self.gen(case={"length": 400, "width": 300})
        c = r["candidates"][0]
        self.assertFalse(c["blocking"])
        first = c["layerList"][0]["places"][0]
        self.assertEqual(first["rect"][1] + first["rect"][3], max(p["rect"][1] + p["rect"][3]
                                                                   for p in c["layerList"][0]["places"]))
        self.assertEqual(first["approach"][1], -20.0)                     # approach from the robot side

    def test_layers_z_and_slip_sheets(self):
        r = self.gen(case={"height": 200}, stack={"layers": 3, "slipSheet": {"where": "every", "every": 2,
                                                                            "thickness": 3}})
        c = r["candidates"][0]
        self.assertEqual([L["zTop"] for L in c["layerList"]], [203.0, 403.0, 606.0])
        self.assertEqual([L["slipSheet"] for L in c["layerList"]], [True, False, True])
        firsts = [L["places"][0]["array"][10] for L in c["layerList"]]
        self.assertEqual(firsts, [1.0, 0.0, 1.0])
        self.assertEqual(c["layerList"][0]["places"][1]["array"][10], 0.0)

    def test_max_layers_by_height_and_weight(self):
        r = self.gen(case={"height": 250, "weight": 0}, stack={"layers": "max"}, pallet={"maxLoadHeight": 1600})
        self.assertEqual(r["candidates"][0]["layers"], 6)
        r = self.gen(case={"height": 250, "weight": 40}, stack={"layers": "max"}, pallet={"maxLoadWeight": 1000})
        self.assertEqual(r["candidates"][0]["layers"], 3)                 # 8 x 40 kg = 320 kg per layer
        r = self.gen(case={"height": 250}, stack={"layers": 9})
        self.assertTrue(any("load height" in w for w in r["candidates"][0]["warnings"]))

    def test_layer_b_interlocks_better_than_a_column_stack(self):
        r = self.gen(case={"length": 300, "width": 200}, optimize={"goal": "stability"})
        c = r["candidates"][0]
        self.assertGreater(c["scores"]["stability"], 90)
        r = self.gen(case={"length": 300, "width": 200}, stack={"layerB": "none"})
        self.assertTrue(all(c["scores"]["stability"] <= 60 for c in r["candidates"]))

    def test_goal_changes_the_ranking(self):
        a = self.gen(case={"length": 400, "width": 300})["candidates"][0]
        b = self.gen(case={"length": 400, "width": 300}, optimize={"goal": "stability"})["candidates"][0]
        self.assertGreaterEqual(a["perLayer"], b["perLayer"])
        self.assertGreaterEqual(b["scores"]["stability"], a["scores"]["stability"])

    def test_corners_transform_to_the_pallet_frame(self):
        # one 400 x 300 case in a corner of a pallet just big enough: check every origin corner
        want = {"front-left": (200, 150, 0.0), "front-right": (150, 200, 90.0),
                "back-right": (200, 150, 0.0), "back-left": (150, 200, 90.0)}
        for corner, (x, y, cdeg) in want.items():
            r = self.gen(pallet={"preset": "custom", "length": 400, "width": 300}, case={"length": 400, "width": 300},
                         robot={"origin": corner}, stack={"layers": 1})
            a = r["candidates"][0]["layerList"][0]["places"][0]["array"]
            self.assertEqual((a[0], a[1], a[3]), (x, y, cdeg), corner)
        # approach (view dx +20, dy -20) in each frame
        for corner, (dx, dy) in {"front-left": (20, -20), "front-right": (-20, -20), "back-right": (-20, 20),
                                 "back-left": (20, 20)}.items():
            self.assertEqual(generator.vec_to_pallet(corner, 20, -20), (dx, dy), corner)

    def test_label_out(self):
        r = self.gen(case={"length": 400, "width": 300, "labelFace": "length-side"}, optimize={"goal": "label-out"})
        self.assertIsNotNone(r["candidates"][0]["scores"]["labelOut"])
        r = self.gen(case={"labelFace": "none"})
        self.assertIsNone(r["candidates"][0]["scores"]["labelOut"])

    def test_small_cases_are_fast(self):
        import time
        for case, want in (((100, 100), 96), ((150, 100), 64)):
            t = time.perf_counter()
            r = self.gen(case={"length": case[0], "width": case[1]})
            self.assertEqual(r["candidates"][0]["perLayer"], want)
            self.assertLess(time.perf_counter() - t, 3.0, case)
        with self.assertRaises(ValueError):
            self.gen(case={"length": 30, "width": 20})                       # 1600 per layer: refused

    def test_compact_form_expands_to_the_same_places(self):
        parts = {"case": {"length": 300, "width": 200}, "stack": {"layers": 4, "slipSheet": {"where": "every",
                                                                                              "every": 2}}}
        full = generator.generate(parts)["candidates"]
        comp = generator.generate(parts, compact=True)["candidates"]
        for f, c in zip(full, comp):
            self.assertNotIn("layerList", c)
            n, arrays = 0, []
            for L in c["layerMeta"]:                                      # what www/app.js expand() does
                for t in c["layerTypes"][L["type"]]:
                    n += 1
                    arrays.append([t["xy"][0], t["xy"][1], L["zTop"], t["xy"][2], t["xy"][3], t["xy"][4],
                                   t["approach"][2], float(L["index"]), float(t["p"]), float(n),
                                   1.0 if L["slipSheet"] and t["p"] == 1 else 0.0, 0.0, 0.0, 0.0])
            self.assertEqual(arrays, [p["array"] for L in f["layerList"] for p in L["places"]])

    def test_bad_inputs(self):
        for bad in ({"case": {"length": "x"}}, {"case": {"length": 5000}}, {"stack": {"layers": 0}},
                    {"robot": {"origin": "middle"}}, {"nope": 1}, {"pallet": {"preset": "xx"}},
                    {"reference": {"frame": "pcs", "pcsSet": ""}}):
            with self.assertRaises(ValueError, msg=bad):
                generator.generate(bad)
        with self.assertRaises(ValueError):
            generator.generate({"case": {"length": 1300, "width": 900}})


def own_layer(layer, order=None):
    return {"source": "own", "boxes": [[p["rect"][0], p["rect"][1], p["rot"]] for p in layer["places"]], "order": order}


class LayoutTest(unittest.TestCase):
    """Hand-built layouts (generator.evaluate)."""

    def setUp(self):
        self.gen = generator.generate({"case": {"length": 300, "width": 200}, "stack": {"layers": 4}})
        self.best = self.gen["candidates"][0]

    def test_a_generated_candidate_rebuilt_by_hand_gives_the_same_places(self):
        c = self.best
        lay = {"layers": [own_layer(c["layerList"][0]), {"source": c["layerB"], "of": 1}, {"source": "copy", "of": 1},
                          {"source": "copy", "of": 2}]}
        r = generator.evaluate(self.gen["inputs"], lay)
        m = r["candidate"]
        self.assertEqual(m["kind"], "manual")
        self.assertEqual((m["total"], m["perLayer"], m["layers"]), (c["total"], c["perLayer"], 4))
        self.assertEqual([p["array"] for L in m["layerList"] for p in L["places"]],
                         [p["array"] for L in c["layerList"] for p in L["places"]])
        self.assertEqual(m["scores"]["stability"], c["scores"]["stability"])
        self.assertEqual([L["type"] for L in m["layerList"]], ["L1", "L2", "L1", "L2"])
        self.assertEqual(r["issues"], [{"overlap": [], "outside": []}] * 4)
        self.assertEqual(generator.save_problems(r), [])

    def test_layers_may_differ_and_order_can_be_set(self):
        L1 = own_layer(self.best["layerList"][0], order=[5, 2])
        L2 = {"source": "own", "boxes": L1["boxes"][:3], "order": None}
        m = generator.evaluate({}, {"layers": [L1, L2]})["candidate"]
        self.assertIsNone(m["perLayer"])
        self.assertEqual(m["total"], len(L1["boxes"]) + 3)
        self.assertEqual([p["i"] for p in m["layerList"][0]["places"][:2]], [5, 2])
        self.assertEqual([p["n"] for L in m["layerList"] for p in L["places"]], list(range(1, m["total"] + 1)))
        self.assertIn("stability", m["layerList"][1])

    def test_overlap_outside_empty_are_reported_and_block_saving(self):
        r = generator.evaluate({}, {"layers": [{"source": "own", "boxes": [[0, 0, 0], [100, 50, 90], [1000, 0, 0]]},
                                               {"source": "own", "boxes": []}]})
        self.assertEqual(r["issues"][0], {"overlap": [0, 1], "outside": [2]})
        text = " ".join(r["candidate"]["warnings"])
        self.assertIn("overlap", text)
        self.assertIn("outside", text)
        self.assertIn("layer 2 is empty", text)
        self.assertEqual(len(generator.save_problems(r)), 2)
        with tempfile.TemporaryDirectory() as d:
            core = Core(d, FakeBus(), log=lambda m: None)
            with self.assertRaises(ValueError):
                core.save_layout("bad", "Bad", {}, {"layers": [{"source": "own", "boxes": [[0, 0, 0], [10, 10, 0]]}]})
            full = core.save_layout("ok", "OK", {}, {"layers": [{"source": "own", "boxes": [[0, 0, 0]]},
                                                                {"source": "mirror-x", "of": 1}]})
            doc = core.library.get("ok", "v1")
            self.assertEqual(full, "ok/v1")
            self.assertEqual(doc["layout"]["layers"][1], {"source": "mirror-x", "of": 1})
            self.assertEqual(doc["candidate"]["layerList"][1]["places"][0]["rect"][0], 1200 - 400)

    def test_bad_layouts(self):
        for bad in ({}, {"layers": []}, {"layers": [{"source": "copy", "of": 1}]},
                    {"layers": [{"source": "own", "boxes": [[0, 0, 45]]}]},
                    {"layers": [{"source": "own", "boxes": [[0, "x", 0]]}]},
                    {"layers": [{"source": "own", "boxes": [[0, 0, 0]], "order": [0, 0]}]},
                    {"layers": [{"source": "own", "boxes": [[0, 0, 0]], "order": [3]}]},
                    {"layers": [{"source": "own", "boxes": []}, {"source": "copy", "of": 2}]},
                    {"layers": [{"source": "spin"}]}):
            with self.assertRaises(ValueError, msg=bad):
                generator.evaluate({}, bad)


class LibraryTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.lib = Library(self.dir.name, log=lambda m: None)
        r = generator.generate({})
        self.inputs, self.cand = r["inputs"], r["candidates"][0]

    def tearDown(self):
        self.dir.cleanup()

    def test_save_versions_activate_delete(self):
        self.assertEqual(self.lib.save("case-a", "Case A", self.inputs, self.cand), "case-a/v1")
        self.assertEqual(self.lib.save("case-a", "Case A", self.inputs, self.cand), "case-a/v2")
        self.assertEqual(self.lib.activate("case-a"), "case-a/v2")
        self.assertEqual(self.lib.activate("case-a/v1"), "case-a/v1")
        with self.assertRaises(NotFound):
            self.lib.activate("case-a/v9")
        with self.assertRaises(NotFound):
            self.lib.activate("nope")
        with self.assertRaises(ValueError):
            self.lib.delete("case-a", "v1")                                   # active
        self.lib.delete("case-a", "v2")
        self.assertEqual([v["version"] for v in self.lib.list()["patterns"][0]["versions"]], ["v1"])
        self.assertEqual(self.lib.save("case-a", "Case A", self.inputs, self.cand), "case-a/v2")

    def test_table_and_reload_from_outside(self):
        self.lib.save("case-a", "Case A", self.inputs, self.cand)
        self.assertEqual(len(self.lib.table["case-a"]["v1"]), self.cand["layers"])
        other = Library(self.dir.name, log=lambda m: None)                   # e.g. a backup written the files
        other.save("case-b", "Case B", self.inputs, self.cand)
        other.activate("case-b")
        self.assertTrue(self.lib.reload_if_changed())
        self.assertEqual(self.lib.active, "case-b/v1")
        self.assertIn("case-b", self.lib.table)
        self.assertFalse(self.lib.reload_if_changed())

    def test_ids_and_csv(self):
        for bad in ("Case", "1a", "a b", "a--b", "a-", "", "x" * 41):
            with self.assertRaises(ValueError, msg=bad):
                self.lib.save(bad, "n", self.inputs, self.cand)
        self.assertEqual(slug("Case A on EUR!"), "case-a-on-eur")
        self.lib.save("case-a", "Case A", self.inputs, self.cand)
        csv = to_csv(self.lib.get("case-a", "v1")).splitlines()
        self.assertEqual(csv[0], "n,layer,place,x,y,z,c,dx,dy,dz,slip_sheet,pick_group")
        self.assertEqual(len(csv), 1 + self.cand["total"])

    def test_resolver_serves_saved_versions(self):
        self.lib.save("case-a", "Case A", self.inputs, self.cand)
        p = Patterns(source=lambda: self.lib.table)
        self.assertEqual(p.resolve([]).children, ["case-a"])
        self.assertEqual(p.resolve(["case-a"]).children, ["v1"])
        leaf = p.resolve(["case-a", "v1", "place", "3"])
        self.assertIsInstance(leaf, Leaf)
        self.assertEqual(leaf.value, self.cand["layerList"][0]["places"][2]["array"])
        self.assertEqual(p.resolve(["case-a", "v1", "place-count"]).value, self.cand["total"])
        self.assertIsInstance(p.resolve(["case-a", "v1", "layer"]), Branch)
        for bad in (["nope"], ["case-a", "v2"], ["case-a", "v1", "place", "0"], ["case-a", "v1", "x"]):
            with self.assertRaises(KeyError, msg=bad):
                p.resolve(bad)


class WebTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        web.core = Core(cls.dir.name, FakeBus(), log=lambda m: None)
        web.RequestHandler.www_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "www")
        cls.server = TcpServer(("127.0.0.1", 0), web.RequestHandler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        web.core.stop()
        cls.dir.cleanup()

    def call(self, method, path, body=None, raw=False):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + BASE + "/api/v1" + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with self.opener.open(req, timeout=10) as r:
                payload = r.read()
                return r.status, payload if raw else json.loads(payload or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def test_pages_and_framework_files_are_served(self):
        for path in ("/", "/patterns", "/framework/ctrlx.js", "/framework/base.css", "/app.js", "/style.css"):
            with self.opener.open(self.base + BASE + path, timeout=5) as r:
                self.assertEqual(r.status, 200, path)

    def test_generate_save_activate_export_import(self):
        status, r = self.call("POST", "/generate", {"case": {"length": 400, "width": 300}})
        self.assertEqual(status, 200)
        self.assertEqual(web.core.config["lastInputs"]["case"]["length"], 400)
        cand = r["candidates"][0]
        status, s = self.call("POST", "/patterns/web-a", {"name": "Web A", "inputs": r["inputs"],
                                                         "candidate": cand["id"], "activate": True})
        self.assertEqual((status, s["saved"], s["active"]), (201, "web-a/v1", "web-a/v1"))
        status, doc = self.call("GET", "/patterns/web-a/v1")
        self.assertEqual(doc["candidate"]["id"], cand["id"])
        self.assertEqual(self.call("GET", "/state")[1]["active"], "web-a/v1")
        status, csv = self.call("GET", "/patterns/web-a/v1/export?format=csv", raw=True)
        self.assertTrue(csv.startswith(b"n,layer,place"))
        status, exported = self.call("GET", "/patterns/web-a/v1/export", raw=True)
        status, imp = self.call("POST", "/import", json.loads(exported))
        self.assertEqual((status, imp["saved"]), (201, "web-a/v2"))
        self.assertEqual(self.call("DELETE", "/patterns/web-a/v1")[0], 400)  # active
        self.assertEqual(self.call("POST", "/patterns/web-a/v2/activate")[1], {"active": "web-a/v2"})
        self.assertEqual(self.call("DELETE", "/patterns/web-a/v1")[0], 204)
        self.assertEqual(self.call("GET", "/patterns/web-a/v1")[0], 404)

    def test_hand_built_layout_evaluate_save_import(self):
        lay = {"layers": [{"source": "own", "boxes": [[0, 0, 0], [400, 0, 0], [0, 300, 90]], "order": [2]},
                          {"source": "rotate180", "of": 1}]}
        status, r = self.call("POST", "/evaluate", {"inputs": {}, "layout": lay})
        self.assertEqual(status, 200)
        self.assertIn("layerTypes", r["candidate"])                       # compact, as /generate
        self.assertEqual(r["candidate"]["total"], 6)
        status, s = self.call("POST", "/patterns/hand", {"name": "Hand", "inputs": r["inputs"], "layout": lay})
        self.assertEqual((status, s["saved"]), (201, "hand/v1"))
        self.assertEqual(self.call("GET", "/patterns")[1]["patterns"][0]["versions"][0]["kind"], "manual")
        status, exported = self.call("GET", "/patterns/hand/v1/export", raw=True)
        status, imp = self.call("POST", "/import", json.loads(exported))
        self.assertEqual((status, imp["saved"]), (201, "hand/v2"))
        self.assertEqual(self.call("GET", "/patterns/hand/v2")[1]["layout"], r["layout"])
        lay["layers"][0]["boxes"].append([10, 10, 0])                         # overlaps: refused
        self.assertEqual(self.call("POST", "/patterns/hand", {"inputs": {}, "layout": lay})[0], 400)
        self.assertEqual(self.call("POST", "/evaluate", {"inputs": {}})[0], 400)

    def test_errors(self):
        status, body = self.call("POST", "/generate", {"case": {"length": "big"}})
        self.assertEqual(status, 400)
        self.assertIn("case.length", body["error"])
        _, r = self.call("POST", "/generate", {})
        self.assertEqual(self.call("POST", "/patterns/web-b", {"inputs": r["inputs"], "candidate": "nope"})[0], 400)
        self.assertEqual(self.call("POST", "/patterns/Bad-Id", {"inputs": r["inputs"], "candidate": "x"})[0], 404)
        self.assertEqual(self.call("POST", "/patterns/web-b/v1/activate")[0], 404)


if __name__ == "__main__":
    unittest.main()
