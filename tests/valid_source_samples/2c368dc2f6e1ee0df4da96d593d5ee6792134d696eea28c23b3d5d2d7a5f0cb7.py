def outer():
    def inner() -> {(x := 0) for _ in ()}:
        pass
    global x
