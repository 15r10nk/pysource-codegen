from ast import parse

tree = parse("class C:\n    values = [(lambda arg=(x := 0): arg) for _ in ()]")
