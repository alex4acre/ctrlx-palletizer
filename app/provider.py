# SPDX-License-Identifier: MIT

"""Data Layer nodes of palletizer (for the PLC, HMIs and other apps), see docs/design.md section 7:

  palletizer/format           int64, layout version of the place array (read-only)
  palletizer/active/pattern   string, the active pattern "<id>/<ver>" (read-only in this demo build)
  palletizer/patterns/**      one wildcard registration, app/patterns.py (demo pattern case-a/v1 for now)

Template example nodes, still used by the template UI until the palletizer UI replaces it:

  palletizer/counter      uint64, counts the worker's cycles (read-only)
  palletizer/setpoint     float64, writable; kept in config.json
  palletizer/state        the app state as JSON text (read-only)

Node types, command nodes and per-kinematic groups: app/framework/provider.py.
"""

from app.patterns import FORMAT, Patterns
from app.wildcard import WildcardBranch


def register(registry, core):
    """Registers the nodes; returns the wildcard branch (unregister it before the provider stops)."""
    registry.add("counter", "Worker cycles since the app started", "uint64", lambda: core.state()["counter"])
    registry.add("setpoint", "Example setpoint (kept in config.json)", "float64",
                 lambda: core.config["setpoint"], write=core.set_setpoint)
    registry.add("state", "App state (JSON)", "json", core.state)
    registry.add("format", "Layout version of the place array", "int64", lambda: FORMAT)
    patterns = Patterns()
    registry.add("active/pattern", "Active pattern <id>/<version>: read once at the start of a pallet", "string",
                 lambda: "case-a/v1")
    branch = WildcardBranch(registry.provider, registry.address("patterns"), patterns.resolve, log=registry.log)
    result = branch.register()
    if result.name != "OK":
        registry.log(f"Registering {branch.address} failed: {result}")
    return branch
