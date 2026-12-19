from __future__ import annotations
def outer():
    name = 0
    def middle():
        def inner(value: name):
            pass
        nonlocal name
