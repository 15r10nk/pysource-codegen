import ast
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from pkgutil import get_data
from typing import NamedTuple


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

    # Some early 3.12 compilers crash instead of rejecting an overflowing
    # inlined comprehension. Keep the last successful depth for each probe
    # and resume with the remaining probes in a fresh interpreter.
    measured: dict[str, int] = {}
    while True:
        result = subprocess.run(
            [sys.executable, "-IS", "-c", probe.decode("utf-8")],
            input="".join(f"{key} {value}\n" for key, value in measured.items()),
            capture_output=True,
            text=True,
            timeout=10,
        )
        for line in result.stdout.splitlines():
            name, depth = line.split()
            measured[name] = int(depth)
        if result.returncode == 0:
            return measured
        if not result.stdout or result.returncode == 1:
            raise RuntimeError("Block-limit probe failed: " + result.stderr)


class BlockCost(NamedTuple):
    """Slots used in the compiler block stack and runtime exception stack."""

    blocks: int = 0
    handlers: int = 0

    @lru_cache
    def plus(self, other: "BlockCost") -> "BlockCost":
        return BlockCost(self.blocks + other.blocks, self.handlers + other.handlers)

    @lru_cache
    def maximum(self, other: "BlockCost") -> "BlockCost":
        return BlockCost(
            max(self.blocks, other.blocks), max(self.handlers, other.handlers)
        )

    @lru_cache
    def increase_to(self, other: "BlockCost") -> "BlockCost":
        return BlockCost(
            max(0, other.blocks - self.blocks), max(0, other.handlers - self.handlers)
        )

    def fits(self, available: "BlockCost") -> bool:
        return self.blocks <= available.blocks and self.handlers <= available.handlers


@dataclass(frozen=True)
class CompilerProfile:
    limit: BlockCost
    generator: BlockCost
    coroutine: BlockCost
    exception_handler: BlockCost
    named_exception_handler: BlockCost
    inline_comprehension: BlockCost
    class_comprehension: BlockCost
    generator_expression: BlockCost
    async_comprehension: BlockCost
    inline_comprehensions: bool
    lazy_annotations: bool
    generic_defaults_in_outer_scope: bool
    nested_comprehension_bindings: bool


def _compiler_profile() -> CompilerProfile:
    cpython = sys.implementation.name == "cpython"
    measured = _capacities() if cpython else {}
    block_limit = measured.get("limit", sys.maxsize)
    # Early 3.12 compilers can overflow their exception stack without exceeding
    # the compiler block stack. 3.12.2/3 gained one extra exception slot.
    separate_handlers = "generator_loops" in measured
    handler_limit = (
        block_limit + int(sys.version_info[:3] >= (3, 12, 2))
        if separate_handlers
        else sys.maxsize
    )

    def cost(name: str) -> BlockCost:
        handlers = measured.get(name, block_limit)
        blocks = measured.get(name + "_loops", handlers)
        return BlockCost(block_limit - blocks, block_limit - handlers)

    generator = cost("generator")
    coroutine = cost("coroutine")
    inline = cost("inline")
    # CPython gh-156091: before 3.13.16, 3.14.8 and 3.15.1 (also on
    # 3.12), the cleanup for saved comprehension locals uses a handler
    # without consuming a static block. Combined with an implicit await
    # this can overflow the compiler's exception stack and crash it.
    # Detect the fix (3.14 backport dd36d014da2) via the inline probe.
    if cpython and sys.version_info >= (3, 12) and not inline.blocks:
        if not separate_handlers:
            handler_limit = block_limit + 1
        inline = BlockCost(handlers=1)

    if separate_handlers:
        # On 3.12.2/3 one hidden handler fits beyond the static limit, so a
        # with-capacity probe alone cannot observe these runtime handlers.
        generator = BlockCost(generator.blocks, 1)
        coroutine = BlockCost(coroutine.blocks, 1)

    # These details changed in maintenance releases too. Compare the raw
    # capacities before accounting for hidden handlers.
    nested = measured.get("nested", block_limit) < measured.get("inline", block_limit)
    generic = measured.get("generic", block_limit) < block_limit
    async_capacity = measured.get("async", block_limit + 1)
    return CompilerProfile(
        limit=BlockCost(block_limit, handler_limit),
        generator=generator,
        coroutine=coroutine,
        exception_handler=cost("handler"),
        named_exception_handler=cost("named_handler"),
        inline_comprehension=inline,
        class_comprehension=cost("class"),
        generator_expression=BlockCost(
            max(0, block_limit - async_capacity), int(separate_handlers)
        ),
        async_comprehension=BlockCost(int(async_capacity <= block_limit)),
        inline_comprehensions=sys.version_info >= (3, 12),
        lazy_annotations=sys.version_info >= (3, 14),
        generic_defaults_in_outer_scope=generic,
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
                eval(ns)
                s = ns
                break
            except:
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
            eval(f"f'{s}'")
        except:
            break
        n += 1

    return n


f_string_expr_limit = calc_f_string_expr_limit()
f_string_format_limit = calc_f_string_format_limit()
