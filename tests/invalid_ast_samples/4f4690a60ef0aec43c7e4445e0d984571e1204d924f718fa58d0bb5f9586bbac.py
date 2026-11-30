from ast import parse

# Lazy future imports are forbidden on Python 3.15. Older versions ignore
# the extra attribute and retain an ordinary future import.
tree = parse("from __future__ import annotations")
tree.body[0].is_lazy = 1
