from ast import parse

tree = parse("def f():\n    [x for x in [] for y in (yield 0)]")
