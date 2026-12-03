def outer():
    async def inner(value: [(x := 0) for _ in ()]):
        pass
    global x
