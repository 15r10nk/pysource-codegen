# Lambda parentheses must be present in the actual stored text.
from ast import arguments
from ast import Constant
from ast import Expr
from ast import Interpolation
from ast import Lambda
from ast import Module
from ast import TemplateStr

tree = Module(body=[Expr(value=TemplateStr(values=[Interpolation(value=Lambda(
  args=arguments(
    posonlyargs=[],
    args=[],
    vararg=None,
    kwonlyargs=[],
    kw_defaults=[],
    kwarg=None,
    defaults=[]
  ),
  body=Constant(
    value=0,
    kind=None
  )
), str='lambda: 0', conversion=-1, format_spec=None)]))], type_ignores=[])
