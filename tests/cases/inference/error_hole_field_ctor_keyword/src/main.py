# A fixed-int constructor with a keyword argument types a field's `_` as its
# class; the analyzer then refuses the keyword, as for a local.
from tpy import int64


class C:
    v: _ = int64(a=3)  # tpyc: error(/'int64' got unexpected keyword argument 'a'/)

    def __init__(self) -> None:
        pass


print(C().v)
