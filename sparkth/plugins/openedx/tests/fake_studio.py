"""A stand-in for Studio's content store that keeps the blocks of one course, for the Studio edit tests.

It answers the requests Sparkth's Open edX tools send, the way Studio does: a block read, its
ancestors, its children, a change, a creation and a deletion.
"""

import json
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import AsyncMock
from urllib.parse import unquote

from sparkth.plugins.openedx.tests.conftest import http_response


@dataclass
class FakeBlock:
    """One block Studio holds.

    Attributes:
        category: The block's type.
        display_name: The title set on the block, or ``None`` when it uses its type's default.
        data: The block's content, or ``None`` for a block without content.
        metadata: The settings set on the block, other than its title.
        children: The usage keys of the blocks it holds, in order.
    """

    category: str
    display_name: str | None = None
    data: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    children: list[str] = field(default_factory=list)


@dataclass
class FakeStudio:
    """Studio's content store for one course.

    Attributes:
        blocks: Every block by usage key.
        requests: Each request, as its method, the usage key it names and its body.
        closed: Read by the HTTP client when it closes.
    """

    blocks: dict[str, FakeBlock]
    requests: list[tuple[str, str, Any]] = field(default_factory=list)
    closed: bool = False
    created: int = 0
    # Once set, Studio answers 500 to every read made after a change, as when it fails mid-turn.
    fails_reads_after_a_change: bool = False

    def __post_init__(self) -> None:
        self.close = AsyncMock()

    def get_parent_or_none(self, locator: str) -> str | None:
        return next((key for key, block in self.blocks.items() if locator in block.children), None)

    def get_changes(self, locator: str) -> list[Any]:
        """The bodies of the changes Studio was sent for a block, in order."""
        return [body for method, key, body in self.requests if method == "PATCH" and key == locator]

    def get_info(self, locator: str) -> dict[str, Any]:
        block = self.blocks[locator]
        info: dict[str, Any] = {
            "id": locator,
            "display_name": block.display_name or block.category.title(),
            "category": block.category,
            "has_children": block.category in ("course", "chapter", "sequential", "vertical"),
            "metadata": {**block.metadata, **({"display_name": block.display_name} if block.display_name else {})},
        }
        if block.category == "problem":
            # Studio answers a problem's weight with its score when it was never set.
            info["metadata"].setdefault("weight", 1)
        if block.data is not None:
            info["data"] = block.data
        return info

    def request(self, method: str, url: str, **kwargs: Any) -> AsyncMock:
        """Answer one request the way Studio does; a block Studio does not hold answers 500."""
        method = str(method)
        body: dict[str, Any] = kwargs.get("json") or {}
        if url.endswith("/children"):
            locator = unquote(url.removesuffix("/children").rsplit("/", 1)[-1])
            self.requests.append(("LIST", locator, None))
            if locator not in self.blocks:
                return http_response(500, "")
            listed = [
                {"block_id": key, "block_type": self.blocks[key].category, "name": self.get_info(key)["display_name"]}
                for key in self.blocks[locator].children
            ]
            return http_response(200, json.dumps({"children": listed}))
        locator = unquote(url.rsplit("/", 1)[-1])
        if not locator.startswith("block-v1:"):
            return self.create(body)
        self.requests.append((method, locator, body))
        if locator not in self.blocks:
            return http_response(500, "")
        if method == "GET":
            if self.fails_reads_after_a_change and any(request[0] == "PATCH" for request in self.requests):
                return http_response(500, "")
            if (kwargs.get("params") or {}).get("fields") == "ancestorInfo":
                parent = self.get_parent_or_none(locator)
                return http_response(200, json.dumps({"ancestors": [{"id": parent}] if parent else []}))
            return http_response(200, json.dumps(self.get_info(locator)))
        if method == "DELETE":
            del self.blocks[locator]
            for block in self.blocks.values():
                if locator in block.children:
                    block.children.remove(locator)
            return http_response(204, "")
        return self.change(locator, body)

    def change(self, locator: str, body: dict[str, Any]) -> AsyncMock:
        """Apply a change as Studio does: empty content is ignored and a setting sent as null is unset."""
        block = self.blocks[locator]
        if body.get("data"):
            block.data = body["data"]
        for key, value in (body.get("metadata") or {}).items():
            if key == "display_name":
                block.display_name = value
            elif value is None:
                block.metadata.pop(key, None)
            else:
                block.metadata[key] = value
        if body.get("children") is not None:
            if set(body["children"]) != set(block.children):
                return http_response(400, json.dumps({"error": "Invalid data, possibly caused by concurrent authors."}))
            block.children = list(body["children"])
        return http_response(200, json.dumps({"id": locator, "data": block.data, "metadata": block.metadata}))

    def create(self, body: dict[str, Any]) -> AsyncMock:
        """Create a block under its parent, with a new usage key."""
        self.created += 1
        parent = body["parent_locator"]
        prefix = parent.split("+type@")[0]
        locator = f"{prefix}+type@{body['category']}+block@new{self.created}"
        self.blocks[locator] = FakeBlock(body["category"], body.get("display_name"))
        self.blocks[parent].children.append(locator)
        self.requests.append(("POST", locator, body))
        return http_response(200, json.dumps({"locator": locator}))
