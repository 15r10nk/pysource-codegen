# Stored text cannot introduce a conversion.
from ast import Constant
from ast import Expr
from ast import Interpolation
from ast import Module
from ast import TemplateStr

tree = Module(body=[Expr(value=TemplateStr(values=[Interpolation(value=Constant(
  value=0,
  kind=None
), str='0!r', conversion=-1, format_spec=None)]))], type_ignores=[])
