"""Measure CPython's block limits in an isolated interpreter."""

import sys
from collections.abc import Iterator
from itertools import count


def statements(
    template: str, body: str = "pass", *, loops: bool = False
) -> Iterator[str]:
    statement = body
    for depth in count(1):
        if loops:
            statement = "for item in iterable:\n    " + statement.replace("\n", "\n    ")
        else:
            managers = ", ".join(["manager"] * depth)
            statement = f"with {managers}:\n    " + body.replace("\n", "\n    ")
        yield template.format(statement=statement.replace("\n", "\n    "))


def measure(previous: dict[str, int]) -> None:
    def probe(name: str, sources: Iterator[str]) -> int:
        if name in previous:
            return previous[name]
        reached = 0
        for depth, source in enumerate(sources, 1):
            try:
                compile(source, "<block-limit probe>", "exec", dont_inherit=True)
            except SyntaxError as error:
                if (
                    name != "async"
                    and "too many statically nested blocks" not in error.msg
                ):
                    raise
                break
            print(name, depth, flush=True)
            reached = depth
        if not reached:
            raise RuntimeError(f"No valid depth for {name}")
        return reached

    def cost(name: str, template: str, body: str = "pass") -> None:
        probe(name, statements(template, body))
        if (3, 12) <= sys.version_info[:3] < (3, 12, 4):
            probe(name + "_loops", statements(template, body, loops=True))

    limit = probe("limit", statements("{statement}"))
    cost("generator", "def function():\n    {statement}\n    yield\n")
    cost("coroutine", "async def function():\n    {statement}\n")
    cost("handler", "try:\n    pass\nexcept:\n    {statement}\n")
    cost("named_handler", "try:\n    pass\nexcept Exception as error:\n    {statement}\n")
    cost("inline", "{statement}", "[item for item in iterable]")
    cost("class", "class Class:\n    {statement}", "[global_name for [] in iterable]")
    if sys.version_info >= (3, 12):
        nested = "[[item for item in iterable] for [] in iterable]"
        generic = "def function[T](value=[item for item in iterable]):\n    pass"
        probe("nested", statements("{statement}", nested))
        probe("generic", statements("{statement}", generic))
    probe(
        "async",
        (
            "result = (item " + "async for item in iterable " * depth + ")"
            for depth in range(1, limit + 2)
        ),
    )


if __name__ == "__main__":
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except ImportError:
        pass

    measure({name: int(depth) for name, depth in map(str.split, sys.stdin)})
