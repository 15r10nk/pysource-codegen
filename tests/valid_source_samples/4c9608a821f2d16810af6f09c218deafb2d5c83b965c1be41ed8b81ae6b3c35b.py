async def outer():
    def inner[T](*, arg=(yield)): pass
    return 0
