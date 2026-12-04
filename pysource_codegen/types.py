import ast
from dataclasses import dataclass
from typing import Dict
from typing import List
from typing import Literal
from typing import Tuple
from typing import Type
from typing import Union


@dataclass
class NodeType:
    fields: Dict[
        str,
        Tuple[str, Literal["?", "*", "*?", ""]],
    ]
    ast_type: Type[ast.AST]


@dataclass
class BuiltinNodeType:
    kind: Union[
        Literal["identifier"], Literal["int"], Literal["string"], Literal["constant"]
    ]


@dataclass
class UnionNodeType:
    options: List[str]
