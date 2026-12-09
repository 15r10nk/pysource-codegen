for (a, *b), (c, *d), *rest in values:
    pass
with manager() as (a, *b), manager() as (c, *d):
    pass
[a for (a, *b), *c in values for d, *e in other]

async def f():
    async for (a, *b), *rest in values:
        pass
    async with manager() as (a, *b), manager() as (c, *d):
        pass
    return [a async for (a, *b), *rest in values]
