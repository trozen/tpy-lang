# A bodyless binding's `self: readonly[Self]` runs on a readonly receiver, and
# the caller sees its write to `out`, as its TPy twin's.
from typing import Self
from tpy import int32, readonly
from tpy.extern import cpp_template, native
import part_positions
import part_selection


@native("std::vector")
class Vec[T]:
    @native("push_back")
    def add(self, value: T) -> None: ...

    @cpp_template("{0}.push_back(static_cast<int32_t>({self}.size()))")
    def fill(self: readonly[Self], out: list[int32]) -> None: ...


class Twin:
    xs: list[int32]

    def __init__(self) -> None:
        self.xs = [1, 2]

    def fill(self: readonly[Self], out: list[int32]) -> None:
        out.append(len(self.xs))


def binding(v: readonly[Vec[int32]], out: list[int32]) -> None:
    # The binding runs on a readonly receiver and writes `out`.
    v.fill(out)  # tpyc: ok


def twin(t: readonly[Twin], out: list[int32]) -> None:
    # Its TPy twin: the same declaration, the same verdict.
    t.fill(out)  # tpyc: ok


def main() -> None:
    v = Vec[int32]()
    v.add(7)
    out: list[int32] = []
    binding(v, out)
    print("binding", out)
    twin(Twin(), out)
    print("twin", out)
    part_positions.main()
    part_selection.main()


main()
