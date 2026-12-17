from __future__ import annotations

import ast
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal
from typing import Union

BuiltinKind = Literal["identifier", "int", "string", "constant"]


@dataclass(frozen=True)
class Field:
    position: tuple[str, str]
    info: TypeInfo
    optional: bool
    repeated: bool


@dataclass(eq=False)
class NodeType:
    name: str
    ast_type: type[ast.AST]
    linked_fields: tuple[str, ...] = ()
    fields: list[Field] = field(default_factory=list)


@dataclass
class BuiltinNodeType:
    kind: BuiltinKind


@dataclass(eq=False)
class UnionNodeType:
    name: str
    options: dict[str, NodeType] = field(default_factory=dict)

    @lru_cache
    def candidates(self, allowed: frozenset[str] | None) -> tuple[str, ...]:
        """Keep schema order when restricting a union to its allowed members."""
        if allowed is None:
            return tuple(self.options)
        return tuple(name for name in self.options if name in allowed)


TypeInfo = Union[NodeType, UnionNodeType, BuiltinNodeType]
