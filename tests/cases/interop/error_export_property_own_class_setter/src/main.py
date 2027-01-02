# An exported setter takes what the exported method takes: `Own[Inner]` is
# refused in the method's words, since CPython keeps the object it passes.
__tpy__ = {"mod": "ext"}
from tpy import int64, Own
from tpy.extern import export


@export
class Inner:
    x: int64

    def __init__(self, x: int64) -> None:
        self.x = x


@export
class Holder:
    _inner: Inner

    def __init__(self) -> None:
        self._inner = Inner(0)

    @property
    def inner(self) -> int64:
        return self._inner.x

    @inner.setter
    def inner(self, v: Own[Inner]) -> None:  # tpyc: error(/borrow form/)
        self._inner = v
