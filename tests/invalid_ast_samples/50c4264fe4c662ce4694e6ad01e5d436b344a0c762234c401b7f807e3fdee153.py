import ast
from ast import TemplateStr  # noqa: F401 - requires template AST nodes

tree = ast.parse('t"{x:>10}"')
tree.body[0].value.values[0].format_spec.values[0].value = '{}'
