# An object crosses to Python as a copy where no view is possible: a method
# returning a field that is reassigned is refused when the field's class has
# `__del__`, so has no copy.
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
class Owner:
    _c: Closes

    def __init__(self, k: int32):
        self._c = Closes(k)

    def swap(self) -> None:
        self._c = Closes(9)

    def get(self) -> Closes:  # tpyc: error(/cannot be copied/)
        return self._c
