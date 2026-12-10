import ast

tree = ast.parse('f"{x:}"')
spec = tree.body[0].value.values[0].format_spec
for _ in range(2):
    part = ast.FormattedValue(
        value=ast.Name(id="width", ctx=ast.Load()),
        conversion=-1,
        format_spec=ast.JoinedStr(values=[]),
    )
    spec.values.append(part)
    spec = part.format_spec
spec.values.append(ast.Constant(value="literal"))
