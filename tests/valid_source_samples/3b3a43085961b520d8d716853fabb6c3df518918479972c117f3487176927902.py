def f[T=int, *Ts=*tuple[str], **P=[int]]():
    pass

async def g[T, U=str, *Ts=*tuple[int], **P=[bytes]]():
    pass

class C[T, U=int, *Ts=*tuple[str], **P=[bytes]]:
    pass

type A[T=int, *Ts=*tuple[str], **P=[bytes]] = tuple[T, *Ts]

def none_default[T=None, U=int]():
    pass
