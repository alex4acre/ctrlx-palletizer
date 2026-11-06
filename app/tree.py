# SPDX-License-Identifier: MIT

"""What a wildcard branch's resolve() returns (app/wildcard.py); kept apart so code and tests that build trees don't
need the Data Layer library."""

from dataclasses import dataclass


@dataclass
class Branch:
    children: list
    description: str = ""


@dataclass
class Leaf:
    type_name: str
    description: str
    value: object
