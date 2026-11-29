from ast import Constant
from ast import Load
from ast import Match
from ast import match_case
from ast import MatchValue
from ast import Module
from ast import Name
from ast import Pass
from ast import UAdd
from ast import UnaryOp

tree = Module(
    body=[
        Match(
            subject=Name(id="x", ctx=Load()),
            cases=[
                match_case(
                    pattern=MatchValue(
                        value=UnaryOp(op=UAdd(), operand=Constant(value=1.5))
                    ),
                    body=[Pass()],
                )
            ],
        )
    ],
    type_ignores=[],
)

# version: 3.14.9
#
# Source:
# match x:
#     case +1.5:
#         pass
#
#
# Error:
#     SyntaxError('invalid syntax', ('<file>', 2, 10, '    case +1.5:\n', 2, 11))
