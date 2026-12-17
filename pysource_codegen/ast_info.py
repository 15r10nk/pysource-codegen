from __future__ import annotations

import ast
import inspect
import sys
from typing import cast

from .types import BuiltinKind
from .types import BuiltinNodeType
from .types import Field
from .types import NodeType
from .types import TypeInfo
from .types import UnionNodeType

comprehensions = {"GeneratorExp", "ListComp", "SetComp", "DictComp"}

_linked_list_fields: dict[str, tuple[str, ...]] = {
    "MatchClass": ("kwd_attrs", "kwd_patterns"),
    "MatchMapping": ("patterns", "keys"),
    "arguments": ("kw_defaults", "kwonlyargs"),
    "Compare": ("ops", "comparators"),
    "Dict": ("keys", "values"),
}

deferred_definitions = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_deferrable = {(cls.__name__, "body") for cls in deferred_definitions} | {
    ("Name", "id"),
    ("Global", "names"),
    ("Nonlocal", "names"),
}

_target_contexts: dict[tuple[str, str], type[ast.expr_context] | None] = {
    # Sequence elements inherit Load, Store or Del from the sequence.
    ("Tuple", "elts"): None,
    ("List", "elts"): None,
    ("Delete", "targets"): ast.Del,
    ("For", "target"): ast.Store,
    ("AsyncFor", "target"): ast.Store,
    ("AnnAssign", "target"): ast.Store,
    ("AugAssign", "target"): ast.Store,
    ("Assign", "targets"): ast.Store,
    ("withitem", "optional_vars"): ast.Store,
    ("comprehension", "target"): ast.Store,
    ("NamedExpr", "target"): ast.Store,
    ("TypeAlias", "name"): ast.Store,
}

_fields_first: dict[str, tuple[str, ...]] = {
    "match_case": ("guard", "pattern", "body"),
    "alias": ("asname",),
    "Try": ("finalbody", "handlers", "body", "orelse"),
    "TryStar": ("finalbody", "handlers", "body", "orelse"),
    **dict.fromkeys(comprehensions, ("generators",)),
    "comprehension": ("is_async",),
    # The value constrains starred targets. On 3.9 the target and simple
    # flag also determine whether the annotation can be postponed.
    "AnnAssign": ("value", "target", "simple") if sys.version_info < (3, 10) else ("value",),
    # Generic annotations need the already-selected type parameters.
    "FunctionDef": ("type_params",),
    "AsyncFunctionDef": ("type_params",),
    "ClassDef": ("type_params",),
}


type_infos: dict[str, TypeInfo] = {}


def _read_fields(node: NodeType, fields_text: str) -> None:
    fields = {}
    for specification in fields_text.split(","):
        field_type, name = specification.split()
        name = sys.intern(name)
        position = (node.name, name)
        # ASDL omits nullable list elements for keyword-only arguments
        # without defaults and for dictionary unpacking.
        nullable = position in (("arguments", "kw_defaults"), ("Dict", "keys"))
        fields[name] = Field(
            position,
            get_info(field_type.rstrip("*?")),
            optional=nullable or "?" in field_type,
            repeated="*" in field_type,
            deferrable=position in _deferrable,
            expr_context=_target_contexts.get(position, ast.Load),
        )

    for name in _fields_first.get(node.name, ()):
        if name in fields:
            node.fields.append(fields.pop(name))
    node.fields.extend(fields.values())


def get_info(name: str) -> TypeInfo:
    if name in type_infos:
        return type_infos[name]

    # Rules repeatedly compare schema names with string literals.
    name = sys.intern(name)
    if name in ("identifier", "int", "string", "constant"):
        builtin = BuiltinNodeType(cast(BuiltinKind, name))
        type_infos[name] = builtin
        return builtin

    ast_type = getattr(ast, name)
    doc = (inspect.getdoc(ast_type) or "").replace("\n", " ")
    # Register each type before following recursive references in its schema.
    if doc.startswith(f"{name} = "):
        union = UnionNodeType(name)
        type_infos[name] = union
        for alternative in doc.partition(" = ")[2].split(" | "):
            option = alternative.partition("(")[0]
            # PyPy only accepts $NUM expressions inside its reverse debugger.
            if option == "RevDBMetaVar":
                continue
            member = get_info(option)
            assert isinstance(member, NodeType), option
            union.options[member.name] = member
        return union

    if doc != name and not (doc.startswith(f"{name}(") and doc.endswith(")")):
        raise ValueError(f"Unknown AST schema for {name}: {doc!r}")

    node = NodeType(name, ast_type, _linked_list_fields.get(name, ()))
    type_infos[name] = node
    if doc != name:
        _read_fields(node, doc[len(name) + 1 : -1])
    return node


assert sys.version_info >= (3, 9)
