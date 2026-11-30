# A `@native` record method's generic `T | None` result read in a generic
# body, empty and engaged, at a value and a reference payload.
__tpy__ = {"includes": ["native_types.hpp"]}

from tpy import int32
from tpy.extern import native


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


@native("CppHolder")
class NativeHolder[T]:
    def __init__(self, v: T) -> None: ...
    def get(self) -> T | None: ...
    def clear(self) -> None: ...


def observe[T](h: NativeHolder[T]) -> bool:
    return h.get() is None  # the trait result tested in a generic body  # tpyc: ok


def main() -> None:
    hi = NativeHolder[int32](3)
    hb = NativeHolder[bool](False)
    hc = NativeHolder[C](C(1))
    print("set", observe(hi), observe(hb), observe(hc))
    # a concrete caller binds the result in its twin form and narrows it
    ri = hi.get()
    rb = hb.get()
    rc = hc.get()
    if ri is not None and rb is not None and rc is not None:
        rc.n = 5  # the class payload is the holder's own object
        print("bound", ri, rb, rc.n)
    rc2 = hc.get()
    if rc2 is not None:
        print("mutated", rc2.n)
    hi.clear()
    hb.clear()
    hc.clear()
    print("cleared", observe(hi), observe(hb), observe(hc))


main()
