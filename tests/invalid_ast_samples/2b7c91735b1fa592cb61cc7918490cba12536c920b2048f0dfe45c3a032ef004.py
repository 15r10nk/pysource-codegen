# A comment cannot replace an interpolation expression.
from ast import Expr
from ast import Interpolation
from ast import Load
from ast import Module
from ast import TemplateStr
from ast import Tuple

tree = Module(body=[Expr(value=TemplateStr(values=[Interpolation(value=Tuple(
  elts=[],
  ctx=Load()
), str='# comment\n', conversion=-1, format_spec=None)]))], type_ignores=[])
