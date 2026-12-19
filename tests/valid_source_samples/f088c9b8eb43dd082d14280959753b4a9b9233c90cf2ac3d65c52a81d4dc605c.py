def f():
    [x for x in (yield 0)]
    {x for x in (yield from [])}
    {x: x for x in (yield 0)}
    (x for x in (yield from []))
