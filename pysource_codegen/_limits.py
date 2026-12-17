import ast
import sys
import subprocess
from dataclasses import dataclass
from typing import NamedTuple

from ._utils import unparse


def supports_format_spec_braces() -> bool:
    # Literal braces in format specs need escapes, even when doubled.
    tree = ast.parse(r'f"{x:\x7b\x7d}"')
    try:
        return ast.dump(ast.parse(unparse(tree))) == ast.dump(tree)
    except (SyntaxError, ValueError):
        return False


format_spec_braces = supports_format_spec_braces()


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


def _with_capacity(template: str, body: str = "pass", *, loops: bool = False) -> int:
    """Measure compiler capacity without executing the probe programs."""
    # Some early 3.12 compilers crash instead of rejecting an overflowing
    # inlined comprehension. Keep the last successfully compiled capacity.
    probe = """
import sys
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
except ImportError:
    pass
template, body, loops = sys.argv[1:]
count = 1
while True:
    statement = 'with ' + ', '.join(['manager'] * count) + ':\\n    ' + body.replace('\\n', '\\n    ')
    if loops == 'True':
        statement = body
        for _ in range(count):
            statement = 'for item in iterable:\\n    ' + statement.replace('\\n', '\\n    ')
    try:
        compile(template.format(statement=statement.replace('\\n', '\\n    ')),
                '<block-limit probe>', 'exec', dont_inherit=True)
    except SyntaxError as error:
        if 'too many statically nested blocks' not in error.msg:
            raise
        break
    print(count, flush=True)
    count += 1
"""
    result = subprocess.run(
        [sys.executable, "-c", probe, template, body, str(loops)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if not result.stdout:
        raise RuntimeError("Block-limit probe failed: " + result.stderr)
    return int(result.stdout.splitlines()[-1])


def _async_comprehension_capacity(block_limit: int) -> int:
    probe = """
import sys
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
except ImportError:
    pass
for count in range(1, int(sys.argv[1]) + 2):
    source = 'result = (item ' + 'async for item in iterable ' * count + ')'
    try:
        compile(source, '<block-limit probe>', 'exec', dont_inherit=True)
    except SyntaxError:
        break
    print(count, flush=True)
"""
    result = subprocess.run(
        [sys.executable, "-c", probe, str(block_limit)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if not result.stdout:
        raise RuntimeError("Async comprehension probe failed: " + result.stderr)
    return int(result.stdout.splitlines()[-1])


class BlockCost(NamedTuple):
    """Slots used in the compiler block stack and runtime exception stack."""

    blocks: int = 0
    handlers: int = 0

    def plus(self, other: "BlockCost") -> "BlockCost":
        return BlockCost(self.blocks + other.blocks, self.handlers + other.handlers)

    def maximum(self, other: "BlockCost") -> "BlockCost":
        return BlockCost(
            max(self.blocks, other.blocks), max(self.handlers, other.handlers)
        )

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
    block_limit = _with_capacity("{statement}") if cpython else sys.maxsize
    # Early 3.12 compilers can overflow their exception stack without exceeding
    # the compiler block stack. 3.12.2/3 gained one extra exception slot.
    separate_handlers = (3, 12) <= sys.version_info[:3] < (3, 12, 4)
    handler_limit = (
        block_limit + int(sys.version_info[:3] >= (3, 12, 2))
        if separate_handlers
        else sys.maxsize
    )

    def cost(template: str, body: str = "pass") -> BlockCost:
        if not cpython:
            return BlockCost()
        handlers = block_limit - _with_capacity(template, body)
        blocks = (
            block_limit - _with_capacity(template, body, loops=True)
            if separate_handlers
            else handlers
        )
        return BlockCost(blocks, handlers)

    generator = cost("def function():\n    {statement}\n    yield\n")
    coroutine = cost("async def function():\n    {statement}\n")
    exception_handler = cost("try:\n    pass\nexcept:\n    {statement}\n")
    named_exception_handler = cost(
        "try:\n    pass\nexcept Exception as error:\n    {statement}\n"
    )
    inline = cost("{statement}", "[item for item in iterable]")
    class_comprehension = cost(
        "class Class:\n    {statement}", "[global_name for [] in iterable]"
    )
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

    # These details changed in maintenance releases too. Probe the compiler
    # instead of maintaining patch-version tables in the generation rules.
    generic_defaults_in_outer_scope = (
        cpython
        and sys.version_info >= (3, 12)
        and _with_capacity(
            "{statement}",
            "def function[T](value=[item for item in iterable]):\n    pass",
        )
        < block_limit
    )
    nested_comprehension_bindings = (
        cpython
        and sys.version_info >= (3, 12)
        and _with_capacity(
            "{statement}", "[[item for item in iterable] for [] in iterable]"
        )
        < _with_capacity("{statement}", "[item for item in iterable]")
    )
    async_capacity = (
        _async_comprehension_capacity(block_limit) if cpython else block_limit + 1
    )
    return CompilerProfile(
        limit=BlockCost(block_limit, handler_limit),
        generator=generator,
        coroutine=coroutine,
        exception_handler=exception_handler,
        named_exception_handler=named_exception_handler,
        inline_comprehension=inline,
        class_comprehension=class_comprehension,
        generator_expression=BlockCost(
            max(0, block_limit - async_capacity), int(separate_handlers)
        ),
        async_comprehension=BlockCost(int(async_capacity <= block_limit)),
        inline_comprehensions=sys.version_info >= (3, 12),
        lazy_annotations=sys.version_info >= (3, 14),
        generic_defaults_in_outer_scope=generic_defaults_in_outer_scope,
        nested_comprehension_bindings=nested_comprehension_bindings,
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
