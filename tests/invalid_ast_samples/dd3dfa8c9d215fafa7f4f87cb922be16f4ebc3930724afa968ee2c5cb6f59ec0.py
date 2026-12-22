from ast import comprehension
from ast import Expr
from ast import ListComp
from ast import Load
from ast import Module
from ast import Name
from ast import Starred
from ast import Store

tree = Module(
    body=[
        Expr(
            value=ListComp(
                elt=Starred(value=Name(id="x", ctx=Load()), ctx=Load()),
                generators=[
                    comprehension(
                        target=Name(id="x", ctx=Store()),
                        iter=Name(id="xs", ctx=Load()),
                        ifs=[],
                        is_async=0,
                    )
                ],
            )
        )
    ],
    type_ignores=[],
)

# version: 3.14.9
#
# Source:
# [*x for x in xs]
#
#
# Error:
#     SyntaxError('iterable unpacking cannot be used in comprehension', ('<file>', 1, 2, '[*x for x in xs]\n', 1, 4))
