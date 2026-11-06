# SPDX-License-Identifier: MIT

"""REST API of palletizer under /palletizer/api/v1, and the UI from www/ (routing, errors, bodies, static files and the
active configuration's load/save hooks: app/framework/web.py). Routes: docs/design.md section 8.
"""

import json

import app
from app import generator
from app.framework.web import ApiHandler, HttpError
from app.library import check_id, to_csv

core = None          # set by main

ID = r"([a-z][a-z0-9-]*)"
VER = r"(v[0-9]+)"


class RequestHandler(ApiHandler):
    BASE = "/" + app.NAME
    VIEWS = ("/patterns",)
    ROUTES = [
        ("GET", r"/state", "get_state"),
        ("GET", r"/config", "get_config"),
        ("GET", r"/options", "get_options"),
        ("POST", r"/generate", "post_generate"),
        ("POST", r"/evaluate", "post_evaluate"),
        ("GET", r"/patterns", "list_patterns"),
        ("POST", r"/import", "post_import"),
        ("GET", rf"/patterns/{ID}/{VER}/export", "export_version"),
        ("POST", rf"/patterns/{ID}/{VER}/activate", "activate_version"),
        ("GET", rf"/patterns/{ID}/{VER}", "get_version"),
        ("DELETE", rf"/patterns/{ID}/{VER}", "delete_version"),
        ("POST", rf"/patterns/{ID}", "save_pattern"),
    ]

    def get_state(self):
        self.send_json(200, core.state())

    def get_config(self):
        self.send_json(200, core.config)

    def get_options(self):
        self.send_json(200, {"presets": generator.PRESETS, "defaults": generator.DEFAULTS,
                             "corners": generator.CORNERS, "layerB": generator.LAYER_B, "goals": generator.GOALS})

    def post_generate(self):
        self.send_json(200, core.generate(self.read_json()))

    def post_evaluate(self):
        d = self.read_json()
        if not isinstance(d.get("inputs"), dict) or not isinstance(d.get("layout"), dict):
            raise HttpError(400, 'needs {"inputs": {...}, "layout": {"layers": [...]}}')
        self.send_json(200, core.evaluate(d["inputs"], d["layout"]))

    def list_patterns(self):
        self.send_json(200, core.library.list())

    def get_version(self, pid, ver):
        self.send_json(200, core.library.get(pid, ver))

    def save_pattern(self, pid):
        d = self.read_json()
        if isinstance(d.get("inputs"), dict) and isinstance(d.get("layout"), dict):
            full = core.save_layout(check_id(pid), d.get("name", ""), d["inputs"], d["layout"])
        elif isinstance(d.get("inputs"), dict) and isinstance(d.get("candidate"), str):
            full = core.save(check_id(pid), d.get("name", ""), d["inputs"], d["candidate"])
        else:
            raise HttpError(400, 'needs {"name": ..., "inputs": {...}, "candidate": "<candidate id>"} '
                                 'or {"name": ..., "inputs": {...}, "layout": {"layers": [...]}}')
        if d.get("activate"):
            core.activate(full)
        self.send_json(201, {"saved": full, "active": core.library.active})

    def activate_version(self, pid, ver):
        self.send_json(200, {"active": core.activate(f"{pid}/{ver}")})

    def delete_version(self, pid, ver):
        core.library.delete(pid, ver)
        self.no_content()

    def export_version(self, pid, ver):
        doc = core.library.get(pid, ver)
        if self.q("format", "json") == "csv":
            self.send_file(to_csv(doc).encode(), f"{pid}-{ver}.csv", "text/csv")
        else:
            self.send_file(json.dumps(doc, indent=1).encode(), f"{pid}-{ver}.json", "application/json")

    def post_import(self):
        """A JSON export: generated (or, hand-built, evaluated) again from its inputs and saved as a new version of its
        id (or of "id")."""
        d = self.read_json()
        try:
            pid = check_id(d.get("id") or "")
            inputs = d["inputs"]
            layout = d.get("layout")
            cand = None if layout else d["candidate"]["id"]
        except (KeyError, TypeError):
            raise HttpError(400, "not a palletizer pattern export") from None
        if layout:
            full = core.save_layout(pid, d.get("name", pid), inputs, layout)
        else:
            full = core.save(pid, d.get("name", pid), inputs, cand)
        self.send_json(201, {"saved": full})

    # --- active configuration --------------------------------------------------------------------

    def configuration_loaded(self):
        core.reload_if_changed()
