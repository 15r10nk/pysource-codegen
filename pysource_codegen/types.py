from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Literal
from typing import Union

ExprContext = Literal["Load", "Store", "Del"]
BuiltinKind = Literal["identifier", "int", "string", "constant"]


@dataclass(frozen=True)
class Field:
    position: tuple[str, str]
    info: TypeInfo
    optional: bool
    repeated: bool
    deferrable: bool = False
    expr_context: ExprContext | None = "Load"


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


TypeInfo = Union[NodeType, UnionNodeType, BuiltinNodeType]
