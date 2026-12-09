def outer[T]():
    def inner[T, U]():
        pass
    class C[T, U]:
        pass
    type A[T, U] = tuple[T, U]

class C[T]:
    def method[T, U](self):
        pass
    class Nested[T, U]:
        pass
    type A[T, U] = tuple[T, U]
