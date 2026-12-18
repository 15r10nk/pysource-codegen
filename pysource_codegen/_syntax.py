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
