# A raw-lock holder (`_RawMutex`: BUGS.md#mutex-field-ctor-member-init-rejects)
# moves but cannot be assigned: each slot write rebuilds it in its storage.
from tpy import int32, Own
from tpy.sync import _RawMutex
import part_frame_and_error_return


class Holder:
    m: _RawMutex
    n: int32

    def __init__(self, n: int32) -> None:
        self.m = _RawMutex()
        self.n = n


def make(n: int32) -> Own[Holder | None]:
    if n < 0:
        return None
    return Holder(n)


def hoist(c: bool) -> None:
    # if/else hoist: each arm's value lands in its own slot.
    if c:
        z = Holder(1)
    else:
        z = Holder(2)
    print("hoist", z.n)


def rebind() -> None:
    # A rebind of a name whose old value is still aliased.
    z = Holder(1)
    a = z
    z = Holder(5)
    a.n += 10
    print("rebind", z.n, a.n)


def walrus(c: bool) -> None:
    # The walrus's owning slot takes the value.
    if c and (w := Holder(7)).n > 0:
        print("walrus", w.n)


def capture() -> None:
    # A match capture read after the match.
    match Holder(8):
        case Holder() as m:
            print("capture_in", m.n)
    print("capture_after", m.n)


def optional_result(n: int32) -> None:
    # An Optional result written into an Optional local: engaged and empty.
    h: Holder | None = None
    h = make(n)
    if h is not None:
        print("optional", h.n)
    else:
        print("optional", "none")


def main() -> None:
    hoist(False)
    rebind()
    walrus(True)
    capture()
    optional_result(3)
    optional_result(-1)
    part_frame_and_error_return.main()


main()
