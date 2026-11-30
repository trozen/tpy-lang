# A generic `-> T | None` result takes the hand-written twin's form per
# instantiation: the value Optional at a value `T`, the pointer at a class.
from tpy import int32
from fixtures import C, V, opt, nothing, show
import part_holder
import part_local
import part_reads
import part_frame
import part_calls
import part_none
import part_none_conc
import part_ternary
# No `match` section: a match over a generic `T | None` is refused
# (BUGS.md#generic-optional-match-refused).


def pass_o[T](o: T | None) -> T | None:
    return o  # the parameter's own form, moved  # tpyc: ok


def fwd[T](x: T) -> T | None:
    return opt(x)  # a forwarded trait result  # tpyc: ok


class Holder[T]:
    def __init__(self, v: T | None) -> None:
        # the field stores a copy at a class T where CPython stores the
        # object itself: the generic owned-storage hedge, right here
        self._val = v  # tpyc: warning(/may copy T \| None into field/)

    def get(self) -> T | None:
        return self._val


def free() -> None:
    # free function: return x / return o / return None / forward
    show("free i", opt(3))
    show("free in", nothing(3))
    show("free b", opt(False))
    show("free bn", nothing(True))
    show("free s", opt("s"))
    t = opt((False,))
    print("free t", t)
    tn = nothing((False,))
    print("free tn", tn)
    show("free po", pass_o(opt(4)))
    show("free pn", pass_o(nothing(4)))
    show("free pb", pass_o(opt(False)))
    show("free pbn", pass_o(nothing(False)))
    show("free f", fwd(6))
    show("free fb", fwd(False))
    v = opt(V("v"))
    if v is not None:
        print("free v", v.s)
    c = C(1)
    rc = opt(c)
    if rc is not None:
        rc.n = 5
    print("free c", c.n)


# module level: a method's trait result bound by a global, tested with
# `is not None`
gh = Holder[int32](3)
gr = gh.get()  # tpyc: type(/int32 \| None/)
if gr is not None:
    print("globals i", gr)
ghb = Holder[bool](False)
grb = ghb.get()
if grb is not None:
    print("globals b", grb)
ghn = Holder[bool](None)
if ghn.get() is None:
    print("globals bn none")


def main() -> None:
    free()
    part_holder.main()
    part_local.main()
    part_reads.main()
    part_frame.main()
    part_frame.main_const()
    part_calls.main()
    part_calls.main_lend()
    part_none.main()
    part_none_conc.main()
    part_holder.main_ro_frame()
    part_ternary.main()
    part_none_conc.main_sources()


main()
