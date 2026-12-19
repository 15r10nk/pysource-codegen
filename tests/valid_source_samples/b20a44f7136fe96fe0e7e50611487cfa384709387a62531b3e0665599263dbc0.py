def outer[T]():
    T = 1
    def inner():
        nonlocal T
