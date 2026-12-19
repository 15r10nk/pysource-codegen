class C:
    def f():
        global __x
        [[(__x := 0) for i in items] for __x in items]
