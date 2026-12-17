from __future__ import annotations

import ast
import inspect
import re
import sys
from typing import cast
from typing import Literal

from .types import BuiltinNodeType
from .types import Field
from .types import NodeType
from .types import UnionNodeType

# Narrow, reusable aliases for literals used in the type model
BuiltinKind = Literal["identifier", "int", "string", "constant"]
comprehensions = ("GeneratorExp", "ListComp", "SetComp", "DictComp")

_linked_list_fields: dict[str, tuple[str, ...]] = {
    "MatchClass": ("kwd_attrs", "kwd_patterns"),
    "MatchMapping": ("patterns", "keys"),
    "arguments": ("kw_defaults", "kwonlyargs"),
    "Compare": ("ops", "comparators"),
    "Dict": ("keys", "values"),
}

_fields_first: dict[str, tuple[str, ...]] = {
    "match_case": ("guard", "pattern", "body"),
    "alias": ("asname",),
    "Try": ("finalbody", "handlers", "body", "orelse"),
    "TryStar": ("finalbody", "handlers", "body", "orelse"),
    **dict.fromkeys(comprehensions, ("generators",)),
    "comprehension": ("is_async",),
    "AnnAssign": ("value",),  # Allows or forbids a starred subscript target.
    # Generic annotations need the already-selected type parameters.
    "FunctionDef": ("type_params",),
    "AsyncFunctionDef": ("type_params",),
    "ClassDef": ("type_params",),
}


type_infos: dict[str, NodeType | BuiltinNodeType | UnionNodeType] = {}


def get_info(name: str) -> NodeType | BuiltinNodeType | UnionNodeType:
    if name in type_infos:
        return type_infos[name]

    elif name in ("identifier", "int", "string", "constant"):
        # Narrow the kind to the expected Literal type for safer typing.
        kind = cast(BuiltinKind, name)
        type_infos[name] = BuiltinNodeType(kind=kind)

    else:
        doc = inspect.getdoc(getattr(ast, name)) or ""
        doc = doc.replace("\n", " ")

        if doc:
            m = re.fullmatch(r"(\w*)", doc)
            if m:
                nt_node = NodeType([], (), getattr(ast, name))
                type_name = m.group(1)
                type_infos[type_name] = nt_node
            else:
                m = re.fullmatch(r"(\w*)\((.*)\)", doc)
                if m:
                    nt_node = NodeType(
                        [], _linked_list_fields.get(name, ()), getattr(ast, name)
                    )
                    type_name = m.group(1)
                    # Register before descending so recursive fields point back here.
                    type_infos[type_name] = nt_node
                    fields = {}
                    for string_field in m.group(2).split(","):
                        field_type, field_name = string_field.split()
                        quantity = ""
                        while (last := field_type[-1]) in "*?":
                            quantity = last + quantity
                            field_type = field_type[:-1]

                        # The ASDL docstrings omit nullable sequence elements:
                        # required keyword-only parameters and dictionary
                        # unpacking both use None instead of an expression.
                        if (type_name, field_name) in (
                            ("arguments", "kw_defaults"),
                            ("Dict", "keys"),
                        ):
                            quantity = "*?"

                        fields[field_name] = Field(
                            (type_name, field_name),
                            get_info(field_type),
                            optional="?" in quantity,
                            repeated="*" in quantity,
                        )
                    for attr in _fields_first.get(name, ()):
                        if attr in fields:
                            nt_node.fields.append(fields.pop(attr))
                    nt_node.fields.extend(fields.values())
                elif doc.startswith(f"{name} = "):
                    doc = doc.split(" = ", 1)[1]
                    nt_union = UnionNodeType(name, {})
                    type_infos[name] = nt_union
                    for alternative in doc.split(" | "):
                        option = alternative.split("(")[0]
                        member = get_info(option)
                        assert isinstance(member, NodeType), option
                        nt_union.options[option] = member

                else:
                    assert False, "can not parse:" + doc
        else:
            assert False, "no doc for " + name

    return type_infos[name]


assert sys.version_info >= (3, 9)
