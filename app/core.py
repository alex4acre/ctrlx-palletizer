# SPDX-License-Identifier: MIT

"""The app's state: the pattern library (app/library.py) and config.json (the editor's last inputs), both in the
app data of the active configuration. Pattern generation: app/generator.py.
"""

import os
import threading
import time

from app import generator
from app.framework.appdata import JsonFile
from app.library import Library

DEFAULTS = {"lastInputs": {}}


class ConfigError(ValueError):
    pass


def validate(cfg: dict) -> dict:
    out = dict(DEFAULTS)
    for key, value in cfg.items():
        if key not in DEFAULTS:
            raise ConfigError(f"unknown setting {key!r}")
        out[key] = value
    if not isinstance(out["lastInputs"], dict):
        raise ConfigError('"lastInputs" must be an object')
    return out


class Core:

    def __init__(self, data_dir: str, bus, log=print):
        self.bus = bus
        self.log = log
        self.lock = threading.RLock()
        self.settings = JsonFile(os.path.join(data_dir, "config.json"), validate, log)
        self.library = Library(data_dir, log)
        self.started = time.time()

    @property
    def config(self) -> dict:
        return self.settings.data

    def update_config(self, changes: dict) -> dict:
        return self.settings.update(changes)

    # --- API used by web.py and provider.py -----------------------------------------------------------

    def state(self) -> dict:
        lib = self.library.list()
        return {"connected": self.bus.is_connected(), "active": lib["active"], "patterns": len(lib["patterns"]),
                "uptime_s": round(time.time() - self.started, 1)}

    def generate(self, inputs: dict) -> dict:
        result = generator.generate(inputs, compact=True)
        try:
            self.update_config({"lastInputs": result["inputs"]})
        except Exception as e:                     # remembering the inputs is a convenience only
            self.log(f"Could not keep the last inputs: {e}")
        return result

    def save(self, pid: str, name: str, inputs: dict, candidate_id: str) -> str:
        """Generates again from the inputs (the browser's copy of a candidate is not trusted) and saves the chosen
        candidate as a new version."""
        result = generator.generate(inputs)
        for cand in result["candidates"]:
            if cand["id"] == candidate_id:
                return self.library.save(pid, name, result["inputs"], cand)
        raise ValueError(f"candidate {candidate_id!r} is not among the results for these inputs")

    def evaluate(self, inputs: dict, layout: dict) -> dict:
        return generator.evaluate(inputs, layout, compact=True)

    def save_layout(self, pid: str, name: str, inputs: dict, layout: dict) -> str:
        """Evaluates a hand-built layout again and saves it as a new version (refused if a layer is empty or cases
        overlap)."""
        result = generator.evaluate(inputs, layout)
        problems = generator.save_problems(result)
        if problems:
            raise ValueError("can't save: " + "; ".join(problems))
        return self.library.save(pid, name, result["inputs"], result["candidate"], result["layout"])

    def activate(self, ref: str) -> str:
        return self.library.activate(ref)

    def reload_if_changed(self):
        self.settings.reload_if_changed()
        self.library.reload_if_changed()

    def start(self):
        pass

    def stop(self):
        pass
