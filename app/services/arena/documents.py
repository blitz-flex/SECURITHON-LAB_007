"""Parsing for submitted YAML. A small file must not be able to cost a lot of work."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import yaml

MAX_NODES = 2_000
MAX_DEPTH = 40
_OPENING = (yaml.SequenceStartEvent, yaml.MappingStartEvent)
_CLOSING = (yaml.SequenceEndEvent, yaml.MappingEndEvent)


def _reject_expensive(text: str) -> None:
    """Aliases let a few hundred bytes describe billions of nodes, and no exercise needs them."""
    depth = 0
    for nodes, event in enumerate(yaml.parse(text, Loader=yaml.SafeLoader)):
        if isinstance(event, yaml.AliasEvent):
            raise yaml.YAMLError("Aliases are not supported")
        depth += isinstance(event, _OPENING) - isinstance(event, _CLOSING)
        if depth > MAX_DEPTH or nodes > MAX_NODES:
            raise yaml.YAMLError("The document is too large")


@lru_cache(maxsize=16)
def load_documents(text: str) -> list[Any]:
    """Every document in `text`, or yaml.YAMLError. The rules share the result, so it is read-only."""
    _reject_expensive(text)
    return list(yaml.safe_load_all(text))
