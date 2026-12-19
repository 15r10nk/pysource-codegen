"""Measure CPython's block limits in an isolated interpreter."""

import sys
from collections.abc import Callable


def nesting_limit(fits: Callable[[int], bool]) -> int:
    """Find the last accepted depth without assuming a fixed compiler limit."""
    low, high = 0, 1
    while fits(high):
        low, high = high, high * 2
    while high - low > 1:
        mid = (low + high) // 2
        if fits(mid):
            low = mid
        else:
            high = mid
    return low


def measure() -> None:
    def fits(source: str, *, asynchronous: bool = False) -> bool:
        try:
            compile(source, "<block-limit probe>", "exec", dont_inherit=True)
        except SyntaxError as error:
            if (
                not asynchronous
                and "too many statically nested blocks" not in error.msg
            ):
                raise
            return False
        return True

    # Each for-loop consumes one static block without pushing an exception
    # handler. A surrounding construct can only reduce the remaining capacity.
    def loops(depth: int, body: str = "pass") -> str:
        lines = ["    " * i + "for item in iterable:" for i in range(depth)]
        return "\n".join([*lines, "    " * depth + body])

    limit = nesting_limit(lambda depth: fits(loops(depth)))
    print("limit", limit)

    def cost(name: str, template: str, body: str = "pass") -> None:
        for depth in range(limit, 0, -1):
            statement = loops(depth, body).replace("\n", "\n    ")
            if fits(template.format(statement=statement)):
                print(name, depth)
                return
        raise RuntimeError(f"No valid depth for {name}")

    cost("generator", "def function():\n    {statement}\n    yield\n")
    cost("coroutine", "async def function():\n    {statement}\n")
    cost("handler", "try:\n    pass\nexcept:\n    {statement}\n")
    cost(
        "named_handler", "try:\n    pass\nexcept Exception as error:\n    {statement}\n"
    )
    cost("inline", "{statement}", "[item for item in iterable]")
    cost("class", "class Class:\n    {statement}", "[global_name for [] in iterable]")
    if sys.version_info >= (3, 12):
        nested = "[[item for item in iterable] for [] in iterable]"
        cost("nested", "{statement}", nested)
    # One extra level distinguishes a free async clause from a costly one.
    for depth in range(limit + 1, 0, -1):
        source = "result = (item " + "async for item in iterable " * depth + ")"
        if fits(source, asynchronous=True):
            print("async", depth)
            return
    raise RuntimeError("No valid async comprehension depth")


if __name__ == "__main__":
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except ImportError:
        pass

    measure()
