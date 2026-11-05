# SPDX-License-Identifier: MIT

"""A Data Layer branch whose nodes are not registered one by one.

One registration, "<root>/**", hands every request below <root> to resolve(parts), where parts is the path below
<root> split at "/" ([] for <root> itself). resolve returns

  Branch(children, description)           a folder: browse lists the children
  Leaf(type_name, description, value)     a value node; type_name as in app/framework/provider.py (TYPES)

and raises KeyError for an address that doesn't exist (answered with DL_INVALID_ADDRESS). Nothing is stored per
node: resolve() is called on every browse, read and metadata request, so it must be fast and must not block.

This lives in the app until it has proved itself; then it is a candidate for the baseline framework (STANDARD.md
section 11).
"""

from dataclasses import dataclass

from comm.datalayer import NodeClass
from ctrlxdatalayer.metadata_utils import AllowedOperation, MetadataBuilder
from ctrlxdatalayer.provider_node import NodeCallback, ProviderNode, ProviderNodeCallbacks
from ctrlxdatalayer.variant import Result, Variant

from app.framework.provider import TYPES, fill, metadata

INVALID_ADDRESS = getattr(Result, "INVALID_ADDRESS", Result.FAILED)


@dataclass
class Branch:
    children: list
    description: str = ""


@dataclass
class Leaf:
    type_name: str
    description: str
    value: object


def folder_metadata(description: str) -> Variant:
    builder = MetadataBuilder(allowed=AllowedOperation.BROWSE, description=description)
    builder.set_node_class(NodeClass.NodeClass.Folder)
    return builder.build()


class WildcardBranch:

    def __init__(self, provider, root: str, resolve, log=print):
        self.provider, self.root, self.resolve, self.log = provider, root.strip("/"), resolve, log
        self.address = self.root + "/**"
        self.node = ProviderNode(ProviderNodeCallbacks(self.on_create, self.on_remove, self.on_browse,
                                                       self.on_read, self.on_write, self.on_metadata))

    def register(self):
        return self.provider.register_node(self.address, self.node)

    def unregister(self):
        self.provider.unregister_node(self.address)

    def parts(self, address: str) -> list:
        address = address.strip("/")
        if address == self.root:
            return []
        if not address.startswith(self.root + "/"):
            raise KeyError(address)
        return [p for p in address[len(self.root) + 1:].split("/") if p]

    def lookup(self, address: str):
        node = self.resolve(self.parts(address))
        if isinstance(node, Leaf) and node.type_name not in TYPES:
            raise ValueError(f"{address}: unknown node type {node.type_name}")
        return node

    def _guard(self, address, cb, answer):
        try:
            answer(self.lookup(address))
        except KeyError:
            cb(INVALID_ADDRESS, None)
        except Exception as e:
            self.log(f"{address}: failed: {e}")
            cb(Result.FAILED, None)

    def on_read(self, userdata, address, data, cb: NodeCallback):
        def answer(node):
            with Variant() as v:
                if isinstance(node, Branch):
                    v.set_array_string([str(c) for c in node.children])
                else:
                    fill(v, node.type_name, node.value)
                cb(Result.OK, v)
        self._guard(address, cb, answer)

    def on_browse(self, userdata, address, cb: NodeCallback):
        def answer(node):
            with Variant() as v:
                v.set_array_string([str(c) for c in node.children] if isinstance(node, Branch) else [])
                cb(Result.OK, v)
        self._guard(address, cb, answer)

    def on_metadata(self, userdata, address, cb: NodeCallback):
        def answer(node):
            meta = (folder_metadata(node.description) if isinstance(node, Branch)
                    else metadata(node.description, node.type_name))
            cb(Result.OK, meta)
        self._guard(address, cb, answer)

    def on_write(self, userdata, address, data, cb: NodeCallback):
        cb(Result.PERMISSION_DENIED, None)

    def on_create(self, userdata, address, data, cb):
        cb(Result.UNSUPPORTED, None)

    def on_remove(self, userdata, address, cb):
        cb(Result.UNSUPPORTED, None)
