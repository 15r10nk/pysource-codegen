from ast import Constant
from ast import Expr
from ast import Interpolation
from ast import Module
from ast import TemplateStr

# The outer text changes the nested expression.
inner = Interpolation(value=Constant(value=1), str="(1)", conversion=-1)
outer = Interpolation(
    value=TemplateStr(values=[inner]), str="t'{2}'", conversion=-1
)
tree = Module(body=[Expr(value=TemplateStr(values=[outer]))], type_ignores=[])
