def outer():
    class C:
        global x
        def inner():
            nonlocal x, __class__
    x = 1
