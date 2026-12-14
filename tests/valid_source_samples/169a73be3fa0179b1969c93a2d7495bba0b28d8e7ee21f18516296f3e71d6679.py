def outer():
    class C:
        x = 1
        def inner():
            nonlocal x
