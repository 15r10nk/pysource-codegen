@decorate(a=1)
def f(a: (lambda a, b: a), b=(lambda a: a), /, c=2, *args, d, e=(lambda args, kwargs: args), **kwargs):
    def inner(a, b=1, *args, d=2, **kwargs):
        return a
    return lambda a=(lambda b: b), b=2, *args, d=3, **kwargs: a

lambda a=(lambda b: b), b=1: (lambda a, b: a)
