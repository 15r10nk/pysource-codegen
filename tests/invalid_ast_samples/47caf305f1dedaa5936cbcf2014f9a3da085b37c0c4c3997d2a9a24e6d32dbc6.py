from ast import Interpolation, parse

tree = parse('from __future__ import annotations\ndef f(a: t"{x}"): pass')
tree.body[1].args.args[0].annotation.values[0].str = None
