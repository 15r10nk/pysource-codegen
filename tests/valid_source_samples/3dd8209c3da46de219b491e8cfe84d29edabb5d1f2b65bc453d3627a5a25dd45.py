def outer():
    import x
    def inner():
        from y import z as x
        nonlocal x
