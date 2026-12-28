__tpy__ = {"mod": "ext"}
# A never-reassigned class-typed field crosses as a view, which copies
# nothing: a class declared `@nocopy`, one holding such a class, and one with
# `__del__` all cross like a copyable one.
from tpy import int32, nocopy
from tpy.extern import export


@export
@nocopy
class Handle:
    k: int32

    def __init__(self, k: int32):
        self.k = k


@export
class Holds:
    h: Handle

    def __init__(self, k: int32):
        self.h = Handle(k)


@export
class Closes:
    k: int32

    def __init__(self, k: int32):
        self.k = k

    def __del__(self) -> None:
        pass


@export
class Owner:
    handle: Handle
    holds: Holds
    closes: Closes

    def __init__(self, k: int32):
        self.handle = Handle(k)
        self.holds = Holds(k + 1)
        self.closes = Closes(k + 2)

    def total(self) -> int32:
        return self.handle.k + self.holds.h.k + self.closes.k
