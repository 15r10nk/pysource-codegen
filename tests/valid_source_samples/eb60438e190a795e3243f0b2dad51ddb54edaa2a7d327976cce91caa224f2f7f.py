@decorate(x=1)
class C(x=g(x=1, y=h(x=2)), y=2, **values, z=3, **values):
    class Nested(x=1, y=2):
        pass

class D(x=1, **{"x": 2}):
    pass

class E(alpha=1, beta=2, gamma=3, delta=4, epsilon=5, zeta=6, eta=7, theta=8):
    pass
