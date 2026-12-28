# A container copies each element at the boundary, which a class with
# `__del__` does not allow; the text does not call it `@nocopy`.
__tpy__ = {"mod": "ext"}
from tpy import int32
from tpy.extern import export


@export
class Closes:
    k: int32

    def __init__(self, k: int32):
        self.k = k

    def __del__(self) -> None:
        pass


@export
def f(cs: list[Closes]) -> int32:  # tpyc: error(/has an exposed-class container element 'Closes' that cannot be copied/)
    return len(cs)
