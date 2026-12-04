# A `for` over a method call whose result is a view (Span, Span[readonly],
# StrView, str, String) compiles like its free-function twin: admitted by the
# result's type, captured as `auto __obj_N = l.items();`.
from tpy import int32, Span, readonly
from fixtures import L, Rec
import part_receivers
import part_temps
import part_frames
import part_positions
import part_bytes


class FixList[T]:
    _data: list[T]

    def __init__(self) -> None:
        self._data = []

    def items(self) -> Span[T]:
        return self._data


def spans() -> None:
    l = L()
    t = 0
    # method -> Span[int32]
    for x in l.items():  # tpyc: ok
        t += x
    print("span:", t)
    t = 0
    # method -> Span[readonly[int32]]
    for x in l.ro_items():  # tpyc: ok
        t += x
    print("ro_span:", t)
    # method -> Span[Rec]: the loop var is the element, so a write through it
    # reaches the receiver's list.
    for r in l.recs():  # tpyc: ok
        r.n += 10
    print("rec_write:", [r.n for r in l._recs])
    t = 0
    # method -> Span[readonly[Rec]]
    for r in l.ro_recs():  # tpyc: ok
        t += r.n
    print("ro_rec:", t)
    t = 0
    # method -> Span[readonly[Rec | None]]: the loop var is the stored
    # Optional, read-only
    for o in l.ro_opts():  # tpyc: ok
        if o is not None:
            t += o.n
    print("ro_opt:", t)
    t = 0
    # @property -> Span[readonly[int32]]
    for x in l.ro_prop:  # tpyc: ok
        t += x
    print("property:", t)
    t = 0
    # an Array field returned as a Span
    for x in l.arr():  # tpyc: ok
        t += x
    print("array_field:", t)
    print("self_items:", l.total())
    g = FixList[int32]()
    g._data.append(4)
    g._data.append(5)
    t = 0
    # a generic class's Span[T] method
    for x in g.items():  # tpyc: ok
        t += x
    print("generic:", t)


def strings() -> None:
    l = L()
    out = ""
    # method -> StrView
    for c in l.text_view():  # tpyc: ok
        out += str(c)
    # method -> str
    for c in l.text():  # tpyc: ok
        out += str(c)
    # method -> String
    for c in l.text_owned():  # tpyc: ok
        out += str(c)
    print("strings:", out)


def mutation() -> None:
    l = L()
    n = 0
    # growing the receiver while iterating its view warns, as the
    # free-function twin does
    for x in l.items():
        if n == 0:
            l.grow()  # tpyc: warning(/Mutation of 'l' while iterating over it/)
        n += 1
        break
    print("grow:", n, len(l._data))


def main() -> None:
    spans()
    strings()
    mutation()
    part_receivers.main()
    part_temps.main()
    part_frames.main()
    part_positions.main()
    part_bytes.main()


GL = L()
gt = 0
# module level: the loop var and the source are globals
for gx in GL.items():  # tpyc: ok
    gt += gx
print("module:", gt)
main()
