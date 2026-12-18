"""Small compiler probes for syntax rules that vary by interpreter.

Only compile fixed snippets, once at import. The generator and checker use
the same answers without depending on an implementation's version numbers.
"""

import ast


def accepts(source: str, *, as_ast: bool = False) -> bool:
    try:
        sample = ast.parse(source) if as_ast else source
        compile(sample, "<syntax probe>", "exec", dont_inherit=True)
    except (SyntaxError, ValueError):
        return False
    return True


delete_debug = accepts("del __debug__")
delete_debug_attribute = accepts("del obj.__debug__")
augment_debug_attribute = accepts("obj.__debug__ += 1")
classdict_parameter = accepts("type A[__classdict__] = int")
debug_pattern_keyword = accepts("match x:\n    case C(__debug__=y): pass")

star_import_scopes = {"module"}
if accepts("class C:\n    from mod import *"):
    star_import_scopes.add("class")
relative_future_import = accepts("from .__future__ import annotations")
import_before_global = accepts("import x\nglobal x")
# CPython visited else before handlers until 3.13 (gh-111123).
else_before_handlers = accepts("try: pass\nexcept E as x: pass\nelse: global x")

# Some compilers compare a walrus target's original spelling with the
# already mangled loop target. Later loop targets always use symbols.
mangle_walrus = not accepts("class C:\n    def f():\n        [(__x := 0) for _C__x in xs]")

# Some compilers validate an async function's local annotations even though
# the bytecode omits them.
async_local_yield_from = accepts("async def f():\n    x: (yield from y)")

_future = "from __future__ import annotations\n"
separate_annotations = accepts(_future + "def f():\n    x: name\n    global name")
postponed_await = accepts(_future + "x: (await f())")
postponed_yield_from = accepts(_future + "x: (yield from it)")
postponed_comprehension_yield = accepts(_future + "x: [(yield x) for x in it]")
# PyPy 3.10+ applies the restrictions throughout the annotation, even
# inside nested lambda and comprehension scopes.
nested_annotation_checks = not accepts(_future + "x: (lambda: (yield 0))")

# PyPy can accept the source but reject the same key in a supplied AST.
mapping_keys = {"Constant", "Attribute"}
if accepts("match x:\n    case {-1: _}: pass", as_ast=True):
    mapping_keys.add("UnaryOp")
if accepts("match x:\n    case {1 + 2j: _}: pass", as_ast=True):
    mapping_keys.add("BinOp")

# PyPy assigns **rest separately from the captures checked across OR arms.
mapping_rest_capture = accepts("match x:\n    case {**a} | {'k': a}: pass")

# PyPy can inline the only element of a list in a later synchronous clause.
starred_singleton_iter = accepts("[0 for i in xs for j in [*ys]]")
