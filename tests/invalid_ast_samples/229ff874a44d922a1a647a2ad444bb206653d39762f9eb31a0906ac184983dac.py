from ast import Interpolation
from ast import parse

tree = parse('from __future__ import annotations\ndef f():\n    a: t"{x}"')
tree.body[1].body[0].annotation.values[0].str = None
