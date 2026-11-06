# SPDX-License-Identifier: MIT

"""Data Layer nodes of palletizer (for the PLC, HMIs and other apps), see docs/design.md section 7:

  palletizer/format           int64, layout version of the place array (read-only)
  palletizer/active/pattern   string "<id>/v<n>"; writable: "<id>" selects the newest version, "<id>/v<n>" that
                              one; an unknown pattern gives DL_INVALID_VALUE
  palletizer/status           the app state as JSON text (read-only)
  palletizer/patterns/**      one wildcard registration (app/patterns.py) serving the saved versions

Node types, command nodes and per-kinematic groups: app/framework/provider.py.
"""

from app.patterns import FORMAT, Patterns
from app.wildcard import WildcardBranch


def register(registry, core):
    """Registers the nodes; returns the wildcard branch (unregister it before the provider stops)."""
    registry.add("format", "Layout version of the place array", "int64", lambda: FORMAT)

    def activate(text):
        try:
            return core.activate(text)
        except KeyError as e:
            raise ValueError(str(e)) from None
    registry.add("active/pattern", "Active pattern <id>/v<n>: read once at the start of a pallet. Write <id> for "
                 "its newest version or <id>/v<n> for that one", "string", lambda: core.library.active,
                 write=activate)
    registry.add("status", "App state (JSON)", "json", core.state)
    patterns = Patterns(source=lambda: core.library.table)
    branch = WildcardBranch(registry.provider, registry.address("patterns"), patterns.resolve, log=registry.log)
    result = branch.register()
    if result.name != "OK":
        registry.log(f"Registering {branch.address} failed: {result}")
    return branch
