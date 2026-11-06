# SPDX-License-Identifier: MIT

"""The pattern library in the app data of the active configuration (docs/design.md section 6):

  <data>/active.json               {"pattern": "<id>/v<n>"}
  <data>/patterns/<id>/v<n>.json   one saved version; never changed after saving

A version file holds the name, the inputs, the chosen candidate with all its computed places, and when it was
saved; a hand-built one also its layout (app/generator.py evaluate()). The Data Layer serves the places from those files, so an app update with a better generator never changes a
saved version. Files replaced from outside (Manage app data, a loaded configuration or backup) are picked up by
reload_if_changed().
"""

import json
import os
import re
import threading
import time

from app.framework.appdata import atomic_write
from app.generator import place_table

ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
VER_RE = re.compile(r"^v([1-9][0-9]{0,5})$")


class NotFound(KeyError):
    pass


def check_id(pid: str) -> str:
    if not isinstance(pid, str) or not ID_RE.match(pid) or "--" in pid or pid.endswith("-"):
        raise ValueError("pattern id: lowercase letters, digits and single hyphens, starting with a letter, "
                         "max 40 characters")
    return pid


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    s = re.sub(r"^[^a-z]+", "", s)[:40].rstrip("-")
    return s or "pattern"


class Library:

    def __init__(self, data_dir: str, log=print):
        self.dir = os.path.join(data_dir, "patterns")
        self.active_path = os.path.join(data_dir, "active.json")
        self.log = log
        self.lock = threading.RLock()
        self.versions = {}          # id -> {ver: header dict}
        self.table = {}             # id -> {ver: [[array, ...] per layer]}, replaced as a whole on every change
        self.active = ""
        self._stamp = None
        self.reload()

    # --- reading -------------------------------------------------------------------------------------

    def _scan_stamp(self):
        items = []
        for root, _dirs, files in os.walk(self.dir):
            for f in files:
                if f.endswith(".json"):
                    try:
                        st = os.stat(os.path.join(root, f))
                        items.append((root, f, st.st_mtime_ns, st.st_size))
                    except OSError:
                        pass
        try:
            st = os.stat(self.active_path)
            items.append(("active", st.st_mtime_ns, st.st_size))
        except OSError:
            pass
        return tuple(sorted(items, key=str))

    def reload(self):
        with self.lock:
            versions, table = {}, {}
            if os.path.isdir(self.dir):
                for pid in sorted(os.listdir(self.dir)):
                    folder = os.path.join(self.dir, pid)
                    if not os.path.isdir(folder) or not ID_RE.match(pid):
                        continue
                    for f in os.listdir(folder):
                        m = VER_RE.match(f[:-5]) if f.endswith(".json") else None
                        if not m:
                            continue
                        try:
                            with open(os.path.join(folder, f)) as fh:
                                doc = json.load(fh)
                            ver = f[:-5]
                            versions.setdefault(pid, {})[ver] = self._header(pid, ver, doc)
                            table.setdefault(pid, {})[ver] = place_table(doc["candidate"])
                        except (OSError, ValueError, KeyError, TypeError) as e:
                            self.log(f"Pattern file {pid}/{f} skipped: {e}")
            active = ""
            try:
                with open(self.active_path) as fh:
                    active = json.load(fh).get("pattern", "")
            except (OSError, ValueError, AttributeError):
                pass
            self.versions, self.table, self.active = versions, table, active
            self._stamp = self._scan_stamp()

    def reload_if_changed(self) -> bool:
        if self._scan_stamp() == self._stamp:
            return False
        self.log("Pattern files changed on disk: reloaded")
        self.reload()
        return True

    @staticmethod
    def _header(pid, ver, doc):
        c = doc["candidate"]
        return {"id": pid, "version": ver, "name": doc.get("name", pid), "saved": doc.get("saved", ""),
                "perLayer": c["perLayer"], "layers": c["layers"], "total": c["total"], "kind": c["kind"],
                "pallet": doc["inputs"]["pallet"], "case": doc["inputs"]["case"]}

    @staticmethod
    def _sorted(vers):
        return sorted(vers, key=lambda v: int(v[1:]))

    def list(self) -> dict:
        with self.lock:
            out = []
            for pid, vers in sorted(self.versions.items()):
                order = self._sorted(vers)
                latest = vers[order[-1]]
                out.append({"id": pid, "name": latest["name"], "versions": [vers[v] for v in order],
                            "latest": order[-1]})
            return {"patterns": out, "active": self.active}

    def get(self, pid: str, ver: str) -> dict:
        path = self._path(pid, ver)
        try:
            with open(path) as fh:
                return json.load(fh)
        except FileNotFoundError:
            raise NotFound(f"{pid}/{ver}") from None

    def _path(self, pid, ver):
        check_id(pid)
        if not VER_RE.match(ver or ""):
            raise NotFound(f"{pid}/{ver}")
        return os.path.join(self.dir, pid, ver + ".json")

    # --- writing -------------------------------------------------------------------------------------

    def save(self, pid: str, name: str, inputs: dict, candidate: dict, layout: dict = None) -> str:
        """Saves a new version of pattern pid; returns "<id>/v<n>". layout: the hand-built layout it came from."""
        check_id(pid)
        name = (name or pid).strip()[:80] or pid
        with self.lock:
            vers = self.versions.get(pid, {})
            n = max((int(v[1:]) for v in vers), default=0) + 1
            ver = f"v{n}"
            doc = {"format": 1, "id": pid, "version": ver, "name": name,
                   "saved": time.strftime("%Y-%m-%dT%H:%M:%S"), "inputs": inputs, "candidate": candidate}
            if layout is not None:
                doc["layout"] = layout
            os.makedirs(os.path.join(self.dir, pid), exist_ok=True)
            atomic_write(self._path(pid, ver), json.dumps(doc, indent=1).encode())
            self.reload()
            return f"{pid}/{ver}"

    def resolve(self, ref: str) -> str:
        """"<id>" (newest version) or "<id>/v<n>" -> "<id>/v<n>"; NotFound if there is no such version."""
        with self.lock:
            pid, _, ver = (ref or "").strip().partition("/")
            vers = self.versions.get(pid)
            if not vers:
                raise NotFound(f"no pattern {pid!r}")
            if not ver:
                ver = self._sorted(vers)[-1]
            if ver not in vers:
                raise NotFound(f"no version {pid}/{ver}")
            return f"{pid}/{ver}"

    def activate(self, ref: str) -> str:
        with self.lock:
            full = self.resolve(ref)
            atomic_write(self.active_path, json.dumps({"pattern": full}).encode())
            self.reload()
            return full

    def delete(self, pid: str, ver: str):
        with self.lock:
            if f"{pid}/{ver}" == self.active:
                raise ValueError("this version is the active pattern: activate another one first")
            path = self._path(pid, ver)
            if not os.path.exists(path):
                raise NotFound(f"{pid}/{ver}")
            os.remove(path)
            folder = os.path.dirname(path)
            if not os.listdir(folder):
                os.rmdir(folder)
            self.reload()


CSV_HEAD = "n,layer,place,x,y,z,c,dx,dy,dz,slip_sheet,pick_group"


def to_csv(doc: dict) -> str:
    lines = [CSV_HEAD]
    for layer in doc["candidate"]["layerList"]:
        for p in layer["places"]:
            a = p["array"]
            lines.append(",".join(str(v) for v in (int(a[9]), int(a[7]), int(a[8]), a[0], a[1], a[2], a[3], a[4],
                                                    a[5], a[6], int(a[10]), int(a[11]))))
    return "\n".join(lines) + "\n"
