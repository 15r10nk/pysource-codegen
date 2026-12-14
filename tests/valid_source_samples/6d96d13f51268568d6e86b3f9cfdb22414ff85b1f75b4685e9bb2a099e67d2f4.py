def outer():
    def inner():
        nonlocal x
    x = 1
