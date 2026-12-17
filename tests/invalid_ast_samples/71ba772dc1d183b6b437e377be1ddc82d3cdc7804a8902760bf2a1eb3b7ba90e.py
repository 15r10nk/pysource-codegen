from ast import MatchAs, parse

tree = parse("match value:\n    case x: pass")
tree.body[0].cases[0].pattern.name = "_"
