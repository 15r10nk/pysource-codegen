async def outer():
    class C[T]((await Base)): pass
