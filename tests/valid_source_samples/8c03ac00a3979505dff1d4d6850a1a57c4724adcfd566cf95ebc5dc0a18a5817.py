def test_yield_in_comprehensions():

    def g():
        [0 for unique_name_0 in (yield 0)]
