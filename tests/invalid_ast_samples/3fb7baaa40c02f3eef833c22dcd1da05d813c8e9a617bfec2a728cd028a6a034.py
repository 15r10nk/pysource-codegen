# The checker accepts this generated AST, but it fails compilation or AST round-trip.
from ast import Constant
from ast import Expr
from ast import FormattedValue
from ast import JoinedStr
from ast import Module
tree = Module(
  body=[
    Expr(
      value=JoinedStr(
        values=[
          FormattedValue(
            value=Constant(
              value=b'',
              kind=None
            ),
            conversion=115,
            format_spec=None
          )
        ]
      )
    )
  ],
  type_ignores=[]
)

# version: 3.9.25
# seed = 8018903416
#
# checker accepts: True
# valid_python: False
#
# SyntaxError: f-string: expecting '}' (<unknown>, line 1)Source:
# f'{b''!s}'
#
#
