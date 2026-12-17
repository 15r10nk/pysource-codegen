import ast
from dataclasses import dataclass
from typing import List
from typing import Literal
from typing import Tuple
from typing import Type
from typing import Union


@dataclass(frozen=True)
class Field:
    name: str
    type_name: str
    optional: bool
    repeated: bool


@dataclass
class NodeType:
    fields: List[Field]
    linked_fields: Tuple[str, ...]
    ast_type: Type[ast.AST]


@dataclass
class BuiltinNodeType:
    kind: Union[
        Literal["identifier"], Literal["int"], Literal["string"], Literal["constant"]
    ]


@dataclass
class UnionNodeType:
    options: List[str]
