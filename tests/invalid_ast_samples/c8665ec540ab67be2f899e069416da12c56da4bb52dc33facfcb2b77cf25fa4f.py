# A bare walrus is parsed as a name and a format specifier.
from ast import Constant
from ast import Expr
from ast import Interpolation
from ast import Module
from ast import Name
from ast import NamedExpr
from ast import Store
from ast import TemplateStr

tree = Module(body=[Expr(value=TemplateStr(values=[Interpolation(value=NamedExpr(
  target=Name(
    id='x',
    ctx=Store()
  ),
  value=Constant(
    value=0,
    kind=None
  )
), str='x:=0', conversion=-1, format_spec=None)]))], type_ignores=[])
