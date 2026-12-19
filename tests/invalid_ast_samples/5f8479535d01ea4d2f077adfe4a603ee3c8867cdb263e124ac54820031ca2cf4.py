# The checker accepts this generated AST, but it fails compilation or AST round-trip.
from ast import AnnAssign
from ast import Constant
from ast import Load
from ast import Module
from ast import Starred
from ast import Store
from ast import Subscript
from ast import Tuple
tree = Module(
  body=[
    AnnAssign(
      target=Subscript(
        value=Constant(
          value=0,
          kind=None
        ),
        slice=Tuple(
          elts=[
            Starred(
              value=Constant(
                value=0,
                kind=None
              ),
              ctx=Load()
            )
          ],
          ctx=Load()
        ),
        ctx=Store()
      ),
      annotation=Constant(
        value=0,
        kind=None
      ),
      value=None,
      simple=0
    )
  ],
  type_ignores=[]
)

# version: 3.9.25
# seed = 8125222994
#
# checker accepts: True
# valid_python: False
#
# SyntaxError: invalid syntax (<unknown>, line 1)Source:
# (0[*0,]): 0
#
#
