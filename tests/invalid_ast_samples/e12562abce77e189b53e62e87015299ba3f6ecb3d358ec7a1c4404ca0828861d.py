from ast import Expr, Module, RevDBMetaVar

tree = Module(body=[Expr(value=RevDBMetaVar(metavar=0))], type_ignores=[])
