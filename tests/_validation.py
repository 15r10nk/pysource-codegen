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
from pysource_codegen._utils import walk_childs_first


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
            [sys.executable, "-c", program],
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
    """Keep normalization from changing the AST supplied by the caller."""
    try:
        return copy.deepcopy(tree)
    except TypeError:
        # CPython 3.15 can compile an implicit keyword.arg default but fail
        # to reconstruct the same node during deepcopy.
        keywords = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.keyword)
            and "arg" not in vars(node)
            and getattr(node, "arg", False) is None
        ]
        if not keywords:
            raise

        # Register every copy first so nested keywords refer to their copies.
        memo = {id(node): ast.keyword.__new__(type(node)) for node in keywords}
        for node in keywords:
            keyword = memo[id(node)]
            vars(keyword).update(copy.deepcopy(vars(node), memo))
            keyword.arg = None
        return copy.deepcopy(tree, memo)


def _normalize_roundtrip(tree: ast.Module) -> None:
    """Normalize type ignores and template text in place."""
    tree.type_ignores = []
    if sys.version_info >= (3, 14):
        for node in walk_childs_first(tree):
            if isinstance(node, ast.Interpolation):
                formatted = ast.JoinedStr(
                    [
                        ast.FormattedValue(
                            value=node.value, conversion=-1, format_spec=None
                        )
                    ]
                )
                source = unparse(formatted)
                # Early 3.14 parsers trim trailing interpolation whitespace.
                # Derive canonical text using this interpreter's template parser.
                template = ast.parse("t" + source[1:], mode="eval").body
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
            if not _roundtrips(tree, source, add_detail):
                return False

            if sys.version_info >= (3, 14):
                for node in ast.walk(tree):
                    if isinstance(node, ast.AnnAssign) and not node.simple:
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

            for node in ast.walk(tree):
                if isinstance(node, ast.BoolOp) and len(node.values) < 2:
                    return False
                if not isinstance(node, ast.JoinedStr) and any(
                    isinstance(child, ast.FormattedValue)
                    for child in ast.iter_child_nodes(node)
                ):
                    return False
            return _compile_python(source, tree, add_detail)
    except Exception as error:
        add_detail(type(error).__name__ + ":", error)
        return False
    return True
