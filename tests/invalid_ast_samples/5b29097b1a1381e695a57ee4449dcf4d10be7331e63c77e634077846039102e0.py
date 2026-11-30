from ast import Add
from ast import BinOp
from ast import Constant
from ast import Load
from ast import Match
from ast import match_case
from ast import MatchValue
from ast import Module
from ast import Name
from ast import Pass

tree = Module(
    body=[
        Match(
            subject=Name(id="x", ctx=Load()),
            cases=[
                match_case(
                    pattern=MatchValue(
                        value=BinOp(
                            left=Constant(value=-1), op=Add(), right=Constant(value=2j)
                        )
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
#     case -1 + 2j:
#         pass
#
# The tree and its source both compile. Parsing the source represents -1 as
# a UnaryOp, so this fixture builds the negative Constant directly.
