"""Small compiler probes for syntax rules that vary by interpreter.

Only compile fixed snippets, once at import. The generator and checker use
the same answers without depending on an implementation's version numbers.
"""


def accepts(source: str) -> bool:
    try:
        compile(source, "<syntax probe>", "exec", dont_inherit=True)
    except SyntaxError:
        return False
    return True


delete_debug = accepts("del __debug__")
delete_debug_attribute = accepts("del obj.__debug__")
augment_debug_attribute = accepts("obj.__debug__ += 1")
debug_pattern_keyword = accepts("match x:\n    case C(__debug__=y): pass")

star_import_scopes = {"module"}
if accepts("class C:\n    from mod import *"):
    star_import_scopes.add("class")
relative_future_import = accepts("from .__future__ import annotations")
import_before_global = accepts("import x\nglobal x")

# Some compilers compare a walrus target's original spelling with the
# already mangled loop target. Later loop targets always use symbols.
mangle_walrus = not accepts("class C:\n    def f():\n        [(__x := 0) for _C__x in xs]")

# Some compilers validate an async function's local annotations even though
# the bytecode omits them.
async_local_yield_from = accepts("async def f():\n    x: (yield from y)")
