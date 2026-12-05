u"text"
f"{value} {value!s} {value!r} {value!a}"
x: int = 1
(x): int = 1
obj.x: int = 1
obj.x, items[0], *rest = values
del obj.x, items[0], rest
lambda x, /, y=0, *args, z=1, **kwargs: x
try:
    raise error from cause
except Exception as error:
    raise
except:
    pass
async def f():
    [x async for x in items]
