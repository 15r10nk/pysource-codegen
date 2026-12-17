from ast import Constant, Expr, Interpolation, Module, TemplateStr

# The outer text changes the nested expression.
inner = Interpolation(value=Constant(value=1), str="(1)", conversion=-1)
outer = Interpolation(
    value=TemplateStr(values=[inner]), str="t'{2}'", conversion=-1
)
tree = Module(body=[Expr(value=TemplateStr(values=[outer]))], type_ignores=[])
