def outer[T=int]():
    def inner[T, U]():
        pass
    class C[T, U]:
        pass
    type A[T, U] = tuple[T, U]

class C[T=int]:
    def method[T, U](self):
        pass
    class Nested[T, U]:
        pass
    type A[T, U] = tuple[T, U]
