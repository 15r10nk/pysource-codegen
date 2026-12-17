from __future__ import annotations

import ast
from dataclasses import dataclass
from functools import cached_property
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

    @cached_property
    def names(self) -> list[str]:
        """Keep schema order for random selection without copying on each draw."""
        return list(self.options)
