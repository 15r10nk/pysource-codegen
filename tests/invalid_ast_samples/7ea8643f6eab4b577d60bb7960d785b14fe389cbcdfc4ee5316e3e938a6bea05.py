from ast import parse

tree = parse("try:\n    pass\nexcept:\n    pass")
tree.body[0].handlers = []
