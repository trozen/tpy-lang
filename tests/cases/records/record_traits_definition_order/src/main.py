# Record traits (Send, Sync, nocopy) do not depend on definition order: a
# class holding a class defined LATER gets the answer its reordered twin gets.
from tpy import Own, Send, Sync, nocopy

import part_builder
import part_deferred
import part_generators
import part_marker_rebuilds
import part_markers
import part_move
import part_nocopy_forms
import part_protocols
import part_shape


def need_send[T: Send](tag: str, v: T) -> None:
    print(tag, "ok")


def need_sync[T: Sync](tag: str, v: T) -> None:
    print(tag, "ok")


# send / sync: SendHolder's field type is defined after it.
class SendHolder:
    def __init__(self, b: Own["Later"]) -> None:
        self.b = b


class Later:
    def __init__(self, x: int) -> None:
        self.x = x


# marker claim: a class declaring Send over a field whose class comes later.
class Claimed(Send):  # tpyc: ok
    def __init__(self, c: Own["LaterSend"]) -> None:
        self.c = c


class LaterSend:
    def __init__(self, x: int) -> None:
        self.x = x


# nocopy: Holder is non-copyable only through Mid, which is defined after it.
@nocopy
class Res:
    def __init__(self, v: int) -> None:
        self.v = v


class Holder:
    def __init__(self, m: Own["Mid"]) -> None:
        self.m = m


class Mid:
    def __init__(self, r: Own[Res]) -> None:
        self.r = r


def peek(h: Holder) -> int:
    return h.m.r.v


def make(v: int) -> Own[Holder]:
    h = Holder(Mid(Res(v)))
    return h  # moved out: the caller owns the object built here


def main() -> None:
    s = SendHolder(Later(1))  # tpyc: is_send(yes) is_sync(yes)
    need_send("send:", s)
    need_sync("sync:", SendHolder(Later(2)))
    c = Claimed(LaterSend(3))  # tpyc: is_send(yes)
    print("marker:", c.c.x)

    h = make(4)
    print("nocopy param:", peek(h))
    xs: list[Holder] = []
    xs.append(h)  # tpyc: ok -- last use of h: moved into the list, never copied
    xs[0].m.r.v = 7  # the stored object is the one make() built
    print("nocopy list:", xs[0].m.r.v, peek(xs[0]))

    part_builder.main()
    part_protocols.main()
    part_generators.main()
    part_move.main()
    part_deferred.main()
    part_nocopy_forms.main()
    part_markers.main()
    part_marker_rebuilds.main()
    part_shape.main()


main()
