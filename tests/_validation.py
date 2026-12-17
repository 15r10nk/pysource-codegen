import ast
import copy
import sys
import warnings
import pickle
import subprocess
from typing import Callable

from pysource_codegen._limits import compiler_profile
from pysource_codegen._utils import equal_ast
from pysource_codegen._utils import unparse


def _compile_python(
    source: str, tree: ast.Module, add_detail: Callable[..., None]
) -> bool:
    if (3, 12) <= sys.version_info[:3] < (3, 12, 4) or (
        compiler_profile.limit.handlers < sys.maxsize
        and any(isinstance(node, ast.comprehension) for node in ast.walk(tree))
    ):
        # Those compilers can crash on overflowing inlined comprehensions.
        # A compiler crash fails the oracle just as a compilation exception does.
        program = """
import ast, pickle, sys
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
except ImportError:
    pass
source, tree = pickle.load(sys.stdin.buffer)
compile(source, '<source>', 'exec', dont_inherit=True)
compile(ast.fix_missing_locations(tree), '<ast>', 'exec', dont_inherit=True)
"""
        # Pickle hits the same implicit keyword.arg bug as deepcopy.
        if sys.version_info[:3] == (3, 15, 0):
            tree = _copy_tree(tree)
        result = subprocess.run(
            [sys.executable, "-IS", "-c", program],
            input=pickle.dumps((source, tree)),
            capture_output=True,
            timeout=10,
        )
        if result.returncode:
            add_detail(
                "Compiler subprocess failed:",
                result.returncode,
                result.stderr.decode(errors="replace"),
            )
            return False
    else:
        compile(source, "<source>", "exec", dont_inherit=True)
        compile(ast.fix_missing_locations(tree), "<ast>", "exec", dont_inherit=True)
    return True


def _copy_tree(tree: ast.Module) -> ast.Module:
    """Copy AST fields and lists, sharing immutable leaves and source locations."""

    def clone(node: ast.AST) -> ast.AST:
        # Bypass constructors. Some 3.15 releases cannot reconstruct a
        # keyword with an implicit arg=None via deepcopy or pickle.
        result = type(node).__new__(type(node))
        vars(result).update(vars(node))
        for field, value in ast.iter_fields(node):
            if isinstance(value, ast.AST):
                value = clone(value)
            elif isinstance(value, list):
                value = [clone(x) if isinstance(x, ast.AST) else x for x in value]
            setattr(result, field, value)
        return result

    result = clone(tree)
    assert isinstance(result, ast.Module)
    return result


def _normalize_roundtrip(tree: ast.Module) -> None:
    """Normalize type ignores and template text in place."""
    tree.type_ignores = []
    if sys.version_info >= (3, 14):
        _normalize_template_text(tree)


def _normalize_template_text(node: ast.AST) -> None:
    # Render nested expressions only after canonicalizing their own text.
    for child in ast.iter_child_nodes(node):
        _normalize_template_text(child)
    if sys.version_info >= (3, 14) and isinstance(node, ast.Interpolation):
        field = ast.Interpolation(
            value=node.value,
            # None requests fresh expression text, despite the str-only stub.
            str=None,  # type: ignore[arg-type]
            conversion=-1,
            format_spec=None,
        )
        # Early 3.14 parsers trim trailing interpolation whitespace.
        # Derive canonical text using this interpreter's template parser.
        source = unparse(ast.TemplateStr(values=[field]))
        template = ast.parse(source, mode="eval").body
        assert isinstance(template, ast.TemplateStr)
        interpolation = template.values[0]
        assert isinstance(interpolation, ast.Interpolation)
        node.str = interpolation.str


def _roundtrips(
    tree: ast.Module, source: str, add_detail: Callable[..., None]
) -> bool:
    # Parse the original source first so stale template text cannot hide
    # a changed expression, conversion or format specifier.
    parsed = ast.parse(source)
    needs_normalization = bool(tree.type_ignores) or (
        sys.version_info >= (3, 14)
        and any(isinstance(node, ast.Interpolation) for node in ast.walk(tree))
    )
    if not needs_normalization:
        return equal_ast(parsed, tree, add_detail)

    normalized = _copy_tree(tree)
    _normalize_roundtrip(normalized)
    _normalize_roundtrip(parsed)
    if not equal_ast(parsed, normalized, add_detail):
        return False
    # Check the canonical text too. Some parsers corrupt Interpolation.str.
    return equal_ast(ast.parse(unparse(normalized)), normalized, add_detail)


def _valid_nodes(tree: ast.Module, add_detail: Callable[..., None]) -> bool:
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.BoolOp) and len(node.values) < 2:
            return False
        if (
            sys.version_info >= (3, 14)
            and isinstance(node, ast.AnnAssign)
            and not node.simple
        ):
            # CPython can omit validation of an unevaluated annotation.
            # Check the same annotation in an evaluated position too.
            annotation = ast.Module(
                body=[
                    ast.AnnAssign(
                        target=ast.Name(id="a", ctx=ast.Store()),
                        annotation=copy.deepcopy(node.annotation),
                        value=ast.Constant(value=None),
                        simple=1,
                    )
                ],
                type_ignores=[],
            )
            if not is_valid_python(annotation, add_detail):
                add_detail("cannot compile annotation", node.annotation)
                return False
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FormattedValue) and not isinstance(
                node, ast.JoinedStr
            ):
                return False
            pending.append(child)
    return True


def is_valid_python(
    tree: ast.Module,
    add_detail: Callable[..., None] = lambda *items: None,
) -> bool:
    """Compile AST and source, and require a normalized AST round-trip.

    This predicate is shared by both sample kinds and both fuzzing paths.
    Generated Python code is never executed.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            # Parse before compiling raw ASTs: malformed trees can crash older
            # CPython compilers instead of raising a Python exception.
            source = unparse(tree)
            return (
                _roundtrips(tree, source, add_detail)
                and _valid_nodes(tree, add_detail)
                and _compile_python(source, tree, add_detail)
            )
    except Exception as error:
        add_detail(type(error).__name__ + ":", error)
        return False
