async def f():
    def inner(x=(yield value)):
        pass
    return value
