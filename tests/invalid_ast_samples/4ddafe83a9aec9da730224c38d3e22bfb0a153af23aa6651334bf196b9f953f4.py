from ast import Interpolation, parse

tree = parse('from __future__ import annotations\nx: t"{a}"')
tree.body[1].annotation.values[0].str = None
