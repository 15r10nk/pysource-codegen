from ast import MatchStar, parse

tree = parse("match value:\n    case [*x]: pass")
tree.body[0].cases[0].pattern.patterns[0].name = "_"
