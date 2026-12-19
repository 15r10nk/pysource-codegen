from ast import ImportFrom, Module, alias

tree = Module(
    body=[ImportFrom(module="x", names=[alias(name="y")], level=True)],
    type_ignores=[],
)
