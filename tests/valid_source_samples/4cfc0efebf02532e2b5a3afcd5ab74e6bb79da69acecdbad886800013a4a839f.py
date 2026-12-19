def f[T, *Ts, **P](T: T):
    pass

async def g[T, U](T: T, U: U):
    pass

class C[T, *Ts, **P]:
    pass

type A[T, *Ts, **P] = tuple[T, *Ts]

def bound[T: (lambda T: T), U]():
    pass

def many[A, B, C, D, E, F, G, H, α]():
    pass
