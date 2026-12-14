async def f():
    async def inner():
        yield value
        return
    return await value
