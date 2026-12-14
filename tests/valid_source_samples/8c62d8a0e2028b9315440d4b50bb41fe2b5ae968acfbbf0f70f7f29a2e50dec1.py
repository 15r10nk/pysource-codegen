def outer():
    T = 1
    class C[T]:
        def inner():
            nonlocal T
