# The checker accepts this generated AST, but it fails compilation or AST round-trip.
from ast import Constant
from ast import Load
from ast import Module
from ast import Pass
from ast import Tuple
from ast import With
from ast import withitem
tree = Module(
  body=[
    With(
      items=[
        withitem(
          context_expr=Tuple(
            elts=[
              Constant(
                value=0,
                kind=None
              )
            ],
            ctx=Load()
          ),
          optional_vars=None
        )
      ],
      body=[
        Pass()
      ],
      type_comment=None
    )
  ],
  type_ignores=[]
)

# version: 3.9.25
# seed = 2287295524
#
# checker accepts: True
# valid_python: False
#
# root.body[0].items[0].context_expr: Constant(value=0) != Tuple(
#   elts=[
#     Constant(value=0)],
#   ctx=Load())Source:
# with (0,):
#     pass
#
#
