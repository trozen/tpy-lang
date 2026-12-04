# `None` alone says nothing about a field's `_`.
class C:
    v: _ = None  # tpyc: error(/cannot deduce '_' in '_' from 'None'; write the type/)

    def __init__(self) -> None:
        pass


C()
