# The checker accepts this generated AST, but it fails compilation or AST round-trip.
from ast import Expr
from ast import Interpolation
from ast import Load
from ast import Module
from ast import TemplateStr
from ast import Tuple
tree = Module(
  body=[
    Expr(
      value=TemplateStr(
        values=[
          Interpolation(
            value=Tuple(
              elts=[],
              ctx=Load()
            ),
            str='',
            conversion=-1,
            format_spec=None
          )
        ]
      )
    )
  ],
  type_ignores=[]
)

# version: 3.14.10
# seed = 5607126702
#
# checker accepts: True
# valid_python: False
#
# SyntaxError: t-string: valid expression required before '}' (<source>, line 1)Source:
# t'{}'
#
#
