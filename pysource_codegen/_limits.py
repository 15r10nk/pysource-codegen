import ast
import subprocess
import sys
from dataclasses import dataclass
from pkgutil import get_data


def has_template_not_equal_parser_bug() -> bool:
    if sys.version_info < (3, 14):
        return False
    tree = ast.parse("t'{0 != 0:}'", mode="eval")
    assert isinstance(tree.body, ast.TemplateStr)
    interpolation = tree.body.values[0]
    assert isinstance(interpolation, ast.Interpolation)
    return interpolation.str != "0 != 0"


template_not_equal_parser_bug = has_template_not_equal_parser_bug()


def has_format_spec_trailing_empty_text() -> bool:
    tree = ast.parse('f"{value:{width}}"', mode="eval")
    assert isinstance(tree.body, ast.JoinedStr)
    part = tree.body.values[0]
    assert isinstance(part, ast.FormattedValue)
    spec = part.format_spec
    assert isinstance(spec, ast.JoinedStr)
    last = spec.values[-1]
    return isinstance(last, ast.Constant) and last.value == ""


format_spec_trailing_empty_text = has_format_spec_trailing_empty_text()


def _capacities() -> dict[str, int]:
    # The package may live in a zip archive. Pass the probe to the isolated
    # interpreter without requiring it to import the package again.
    probe = get_data("pysource_codegen", "_probe.py")
    assert probe is not None

    result = subprocess.run(
        [sys.executable, "-IS", "-c", probe.decode("utf-8")],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    return {
        name: int(depth) for name, depth in map(str.split, result.stdout.splitlines())
    }


@dataclass(frozen=True)
class CompilerProfile:
    limit: int
    generator: int
    coroutine: int
    exception_handler: int
    named_exception_handler: int
    inline_comprehension: int
    class_comprehension: int
    generator_expression: int
    async_comprehension: int
    inline_comprehensions: bool
    nested_comprehension_bindings: bool


def _compiler_profile() -> CompilerProfile:
    cpython = sys.implementation.name == "cpython"
    measured = _capacities() if cpython else {}
    block_limit = measured.get("limit", sys.maxsize)

    def cost(name: str) -> int:
        return block_limit - measured.get(name, block_limit)

    # Some compilers save nested bindings in the outer comprehension too.
    nested = measured.get("nested", block_limit) < measured.get("inline", block_limit)
    async_capacity = measured.get("async", block_limit + 1)
    return CompilerProfile(
        limit=block_limit,
        generator=cost("generator"),
        coroutine=cost("coroutine"),
        exception_handler=cost("handler"),
        named_exception_handler=cost("named_handler"),
        inline_comprehension=cost("inline"),
        class_comprehension=cost("class"),
        generator_expression=max(0, block_limit - async_capacity),
        async_comprehension=int(async_capacity <= block_limit),
        inline_comprehensions=sys.version_info >= (3, 12),
        nested_comprehension_bindings=nested,
    )


compiler_profile = _compiler_profile()


def calc_f_string_expr_limit() -> int:
    n = 0
    s = "1"
    while True:
        for q in ("'", '"', '"""', "'''"):
            ns = "f" + q + "{" + s + "}" + q

            try:
                compile(ns, "<f-string probe>", "eval", dont_inherit=True)
                s = ns
                break
            except SyntaxError:
                continue
        else:
            return n
        n += 1


def calc_f_string_format_limit() -> int:
    n = 0
    s = "{1}"
    while True:
        s = "{2:" + s + "}"

        try:
            compile(f"f'{s}'", "<f-string probe>", "eval", dont_inherit=True)
        except SyntaxError:
            break
        n += 1

    return n


f_string_expr_limit = calc_f_string_expr_limit()
f_string_format_limit = calc_f_string_format_limit()
