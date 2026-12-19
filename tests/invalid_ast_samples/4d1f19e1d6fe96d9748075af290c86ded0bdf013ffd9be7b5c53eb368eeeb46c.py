# The implicit arg=None in **kwargs must survive annotation validation.
from ast import AnnAssign, Call, Load, Module, Name, Store, keyword

tree = Module(
    body=[
        AnnAssign(
            target=Name(id="a", ctx=Store()),
            annotation=Call(
                func=Name(id="f", ctx=Load()),
                args=[],
                keywords=[keyword(value=Name(id="kwargs", ctx=Load()))],
            ),
            value=None,
            simple=0,
        )
    ],
    type_ignores=[],
)
