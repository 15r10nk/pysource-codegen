def outer():
    def inner():
        nonlocal x
    def sibling(value=(x := 1)):
        pass
