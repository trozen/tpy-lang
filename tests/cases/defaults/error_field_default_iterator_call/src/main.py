# A field default may not call a user function declared to return an Iterator, imported
# or local.
from tpy import int32
from gens import gen


class D:
    n: int32 = sum(gen())  # tpyc: error(/Default field value must be a constant expression/)

    def __init__(self) -> None:
        pass


print(D().n)
