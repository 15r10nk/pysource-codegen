def outer():
    def inner(value: [(lambda y=(x := 0): y) for _ in ()]):
        pass
    global x
