from ast import Constant
from ast import Expr
from ast import Load
from ast import Module
from ast import Starred

# Starred is an expression node, but cannot stand alone as a statement.
tree = Module(body=[Expr(value=Starred(value=Constant(value=0), ctx=Load()))], type_ignores=[])
