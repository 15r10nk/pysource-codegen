from ast import parse
from ast import TryStar

tree = parse("for x in []:\n    try:\n        pass\n    except Exception:\n        break")
original = tree.body[0].body[0]
tree.body[0].body[0] = TryStar(
    body=original.body, handlers=original.handlers, orelse=[], finalbody=[]
)
