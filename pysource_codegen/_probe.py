"""Measure CPython's block limits in an isolated interpreter."""

import sys
from collections.abc import Iterator


def statements(template: str, body: str = "pass") -> Iterator[str]:
    # Each for-loop consumes one static block without also pushing an
    # exception handler. This isolates the limit that raises SyntaxError.
    statement = body
    while True:
        statement = "for item in iterable:\n    " + statement.replace("\n", "\n    ")
        yield template.format(statement=statement.replace("\n", "\n    "))


def measure() -> None:
    def probe(name: str, sources: Iterator[str]) -> int:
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
            reached = depth
        if not reached:
            raise RuntimeError(f"No valid depth for {name}")
        print(name, reached)
        return reached

    def cost(name: str, template: str, body: str = "pass") -> None:
        probe(name, statements(template, body))

    limit = probe("limit", statements("{statement}"))
    cost("generator", "def function():\n    {statement}\n    yield\n")
    cost("coroutine", "async def function():\n    {statement}\n")
    cost("handler", "try:\n    pass\nexcept:\n    {statement}\n")
    cost("named_handler", "try:\n    pass\nexcept Exception as error:\n    {statement}\n")
    cost("inline", "{statement}", "[item for item in iterable]")
    cost("class", "class Class:\n    {statement}", "[global_name for [] in iterable]")
    if sys.version_info >= (3, 12):
        nested = "[[item for item in iterable] for [] in iterable]"
        cost("nested", "{statement}", nested)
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

    measure()
