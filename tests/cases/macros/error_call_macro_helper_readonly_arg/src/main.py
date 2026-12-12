# A readonly value at a macro-emitted helper's mutable parameter is refused,
# naming the argument by position: the helper's parameter names are
# generated.
from tpy import int32, readonly
from hm import push


class C:
    xs: list[int32]

    def __init__(self) -> None:
        self.xs = [1]

    @readonly
    def go(self) -> int32:
        return push(self.xs)  # tpyc: error(/Cannot pass readonly\[list\[int32\]\] as mutable list\[int32\] in argument 1$/)


print(C().go())
