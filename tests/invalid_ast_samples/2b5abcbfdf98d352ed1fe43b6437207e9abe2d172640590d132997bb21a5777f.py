import ast
from ast import TemplateStr  # noqa: F401 - requires template AST nodes

tree = ast.parse('t"{x:}"')
spec = tree.body[0].value.values[0].format_spec
for _ in range(3):
    part = ast.FormattedValue(
        value=ast.Name(id="width", ctx=ast.Load()),
        conversion=-1,
        format_spec=ast.JoinedStr(values=[]),
    )
    spec.values.append(part)
    spec = part.format_spec
