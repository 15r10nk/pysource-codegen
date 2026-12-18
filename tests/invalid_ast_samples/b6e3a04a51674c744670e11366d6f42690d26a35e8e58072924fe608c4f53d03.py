# Python 3.9.0 cannot parse a starred with-item target (bpo-41979).
from ast import *
tree = Module(
  body=[
    With(
      items=[
        withitem(
          context_expr=Constant(
            value=0,
            kind=None
          ),
          optional_vars=Tuple(
            elts=[
              Starred(
                value=Attribute(
                  value=Constant(
                    value=0,
                    kind=None
                  ),
                  attr='unique_name_0',
                  ctx=Store()
                ),
                ctx=Store()
              )
            ],
            ctx=Store()
          )
        )
      ],
      body=[
        Pass()
      ],
      type_comment=None
    )
  ],
  type_ignores=[]
)
