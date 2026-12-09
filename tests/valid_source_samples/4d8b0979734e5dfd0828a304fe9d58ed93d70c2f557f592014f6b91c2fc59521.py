def f(x=(lambda x: x), /, **kwargs):
    return f(1, x=2)

def g(ä, /, β=1, *, γ, δ=2):
    pass
