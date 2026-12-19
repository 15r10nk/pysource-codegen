from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from dataclasses import field
from typing import Literal
from typing import TYPE_CHECKING
from typing import Union

if sys.version_info >= (3, 10):
    from types import EllipsisType
elif TYPE_CHECKING:
    from builtins import ellipsis as EllipsisType
else:
    EllipsisType = type(...)

ConstantValue = Union[str, int, float, complex, bytes, bool, None, EllipsisType]

BuiltinKind = Literal["identifier", "int", "string", "constant"]


@dataclass(frozen=True)
class Field:
    position: tuple[str, str]
    info: TypeInfo
    optional: bool
    repeated: bool
    deferrable: bool = False
    expr_context: type[ast.expr_context] | None = ast.Load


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
