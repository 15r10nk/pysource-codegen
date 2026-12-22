from ast import Constant
from ast import Load
from ast import Match
from ast import match_case
from ast import MatchAs
from ast import MatchMapping
from ast import Module
from ast import Name
from ast import Pass

tree = Module(
    body=[
        Match(
            subject=Name(id="x", ctx=Load()),
            cases=[
                match_case(
                    pattern=MatchMapping(
                        keys=[Constant(value=(1 + 2j))], patterns=[MatchAs()]
                    ),
                    body=[Pass()],
                )
            ],
        )
    ],
    type_ignores=[],
)

# version: 3.15.1
#
# Source:
# match x:
#     case {(1+2j): _}:
#         pass
#
#
# Error:
#     SyntaxError('invalid syntax', ('<file>', 2, 11, '    case {(1+2j): _}:\n', 2, 12))
