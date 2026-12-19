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
            value=JoinedStr(
              values=[
                Constant(
                  value="'",
                  kind=None
                )
              ]
            ),
            conversion=97,
            format_spec=None
          ),
          Constant(
            value='\'\'\'"""',
            kind=None
          )
        ]
      )
    )
  ],
  type_ignores=[]
)

# version: 3.9.25
# seed = 3559859140
#
# checker accepts: True
# valid_python: False
#
# SyntaxError: unexpected character after line continuation character (<source>, line 1)Source:
# f"{f"'"!a}'''\"\"\""
#
#
