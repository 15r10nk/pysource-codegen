from __future__ import annotations

import ast
from dataclasses import dataclass
from functools import lru_cache
from typing import List
from typing import Literal
from typing import Tuple
from typing import Type
from typing import Union


@dataclass(frozen=True)
class Field:
    position: tuple[str, str]
    info: NodeType | UnionNodeType | BuiltinNodeType
    optional: bool
    repeated: bool


@dataclass(eq=False)
class NodeType:
    fields: List[Field]
    linked_fields: Tuple[str, ...]
    ast_type: Type[ast.AST]


@dataclass
class BuiltinNodeType:
    kind: Union[
        Literal["identifier"], Literal["int"], Literal["string"], Literal["constant"]
    ]


@dataclass(eq=False)
class UnionNodeType:
    name: str
    options: dict[str, NodeType]

    @lru_cache
    def candidates(self, allowed: frozenset[str] | None) -> tuple[str, ...]:
        """Keep schema order when restricting a union to its allowed members."""
        if allowed is None:
            return tuple(self.options)
        return tuple(name for name in self.options if name in allowed)
