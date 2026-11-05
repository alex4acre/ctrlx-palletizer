# SPDX-License-Identifier: MIT

"""Palletizer: Pallet patterns with optimized place positions on the Data Layer"""

# The app's identity (ctrlx-baseline STANDARD.md, "Identity"); everything else is derived from it.
NAME = "palletizer"          # snap name = URL /palletizer = Data Layer root palletizer/ = app data folder palletizer/
TITLE = "Palletizer"       # sidebar entry
ENV = "PALLETIZER"           # prefix of the development settings: PALLETIZER_FAKE, PALLETIZER_PORT, PALLETIZER_DATA, ...
PORT = 12635           # TCP port in development (in the snap: the proxy's unix socket)
