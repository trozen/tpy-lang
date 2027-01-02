# Which class's setter a store may run, decided where a loop is entered: by the
# class the receiver has there. The None tests before the loop end only then.
from tpy import int32
from fixtures import B
from relay import mk_far
import part_receiver
import part_region
import part_deref
import part_imported

limit: int32 | None = 3


class Plain:
    p: int32

    def __init__(self) -> None:
        self.p = 0


class Wipe:
    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self, v: B) -> None:
        global limit
        v.c = None
        limit = None


class Holder:
    h: Wipe | None

    def __init__(self) -> None:
        self.h = Wipe()


# Nothing in the loop rebinds `h`: it stays the `Plain` it is narrowed to. (Any
# call ends the test of a global, so the loop makes none.)
def narrowed_plain(h: Plain | Wipe) -> None:
    total = 0
    i = 0
    if isinstance(h, Plain) and limit is not None:
        while i < 2:
            total += limit  # tpyc: ok
            h.p = i
            i += 1
    print("narrowed plain", total)


def narrowed_wipe(h: Plain | Wipe, x: B) -> None:
    if isinstance(h, Wipe) and x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("narrowed wipe", v)
            except AttributeError:
                print("narrowed wipe None")
            h.p = x


# A field is asked by its declared type, an `Optional`.
def optional(o: Holder, x: B) -> None:
    if o.h is not None and x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("optional", v)
            except AttributeError:
                print("optional None")
            if o.h is not None:
                o.h.p = x


# The class of `w` is declared in a module only `relay` imports.
def relayed(x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("relayed", v)
            except AttributeError:
                print("relayed None")
            w = mk_far()
            w.near = x


def main() -> None:
    narrowed_plain(Plain())
    narrowed_wipe(Wipe(), B(1))
    optional(Holder(), B(1))
    relayed(B(1))
    part_receiver.main()
    part_region.main()
    part_deref.main()
    part_imported.main()


main()

# Module level: no function can rebind a global of a class type.
gh: Plain | Wipe = Plain()
limit = 5
total = 0
i = 0
if isinstance(gh, Plain) and limit is not None:
    while i < 2:
        total += limit  # tpyc: ok
        gh.p = i
        i += 1
print("module", total)
