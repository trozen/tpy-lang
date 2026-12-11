# A rebound str / int / bytes parameter's incoming storage is renamed
# `__param_<n>` by one decision every signature printer spells.
from typing import Iterable, Sized

from tpy import int32

import part_nested
import part_inverse


# Free function with a protocol parameter: the template signature renames `s`.
def proto_str(s: str, xs: Iterable[int]) -> str:
    for x in xs:
        s = s + str(x)  # tpyc: ok
    return s


# The int twin: `const BigInt&` renamed, the body's BigInt copy rebinds.
def proto_int(n: int, xs: Iterable[int]) -> int:
    for x in xs:
        n = n + x  # tpyc: ok
    return n


class W:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    # Method with a protocol parameter.
    def m(self, s: str, xs: Iterable[int]) -> str:
        for x in xs:
            s = s + self.tag + str(x)  # tpyc: ok
        return s


# The Optional[Protocol] template with a rebound str parameter.
def opt_proto(items: Sized | None, s: str) -> int32:
    s = s + "?"  # tpyc: ok
    if not isinstance(items, Sized):
        return -1
    return len(items) + len(s)


# A union parameter named `self` in a plain body: its narrowing alias is
# `__self`, which only a resumable frame's receiver reserves.
def self_named(self: int | str) -> str:
    if isinstance(self, int):
        return "int " + str(self + 1)  # tpyc: ok
    return "str " + self


# Optional[str] parameter rebound on the None path.
def opt_str(s: str | None) -> str:
    if s is None:
        s = "dflt"  # tpyc: ok
    return s


def main() -> None:
    print("proto_str", proto_str("a", [1, 2]))
    print("proto_int", proto_int(10, [1, 2]))
    print("method", W("-").m("a", [1, 2]))
    xs = [1, 2, 3]
    print("opt_proto", opt_proto(xs, "ab"))
    # The None arm of the Optional[Protocol] template.
    print("opt_proto_none", opt_proto(None, "ab"))
    print("opt_str", opt_str(None), opt_str("q"))
    print("self_named", self_named(1), self_named("a"))
    part_nested.main()
    part_inverse.main()


main()
