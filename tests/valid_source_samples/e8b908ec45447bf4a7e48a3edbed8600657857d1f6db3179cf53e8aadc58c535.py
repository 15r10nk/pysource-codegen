def enclosing():
    x = 0
    def outer():
        def inner() -> {(x := 0): 0 for _ in ()}:
            pass
        nonlocal x
