from ast import parse
from ast import TryStar

tree = parse('with 0, 0, 0, 0, 0, 0:\n    with 0, 0, 0, 0, 0, 0:\n        with 0, 0, 0, 0, 0:\n            try:\n                pass\n            except* 0:\n                pass\n            finally:\n                with 0, 0, 0, 0:\n                    pass')
assert isinstance(tree.body[0].body[0].body[0].body[0], TryStar)
