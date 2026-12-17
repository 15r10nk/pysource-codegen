from ast import Attribute, Load, Match, MatchValue, Module, Name, Pass, match_case

pattern = MatchValue(value=Attribute(value=Name(id="_", ctx=Load()), attr="x", ctx=Load()))
case = match_case(pattern=pattern, body=[Pass()])
tree = Module(body=[Match(subject=Name(id="x", ctx=Load()), cases=[case])], type_ignores=[])
