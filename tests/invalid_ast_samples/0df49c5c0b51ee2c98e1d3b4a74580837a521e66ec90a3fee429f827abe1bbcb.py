from ast import Load, Match, MatchClass, Module, Name, Pass, match_case

pattern = MatchClass(
    cls=Name(id="_", ctx=Load()), patterns=[], kwd_attrs=[], kwd_patterns=[]
)
case = match_case(pattern=pattern, body=[Pass()])
tree = Module(body=[Match(subject=Name(id="x", ctx=Load()), cases=[case])], type_ignores=[])
