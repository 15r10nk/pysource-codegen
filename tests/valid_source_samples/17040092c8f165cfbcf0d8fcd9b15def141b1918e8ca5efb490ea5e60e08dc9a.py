def outer():
    def inner(value: [(lambda: (x := 0)) for _ in ()]):
        pass
    global x
