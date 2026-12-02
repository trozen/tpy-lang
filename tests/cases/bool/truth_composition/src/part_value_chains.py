# A value select over one source chain (`a or b or c`) at an owned return,
# with a fresh operand first, and at a field store.
# Every one of these slots owns its value, so it copies the chosen operand
# (the warning says so) and the rows read it, never write it. The chain
# tests the operand it selects again
# (BUGS.md#value-select-chain-retests-left).
from tpy import Own, int32


class C:
    def __init__(self, tag: int32, v: bool) -> None:
        self.tag = tag
        self.v = v

    def __bool__(self) -> bool:
        return self.v


def make() -> Own[list[int32]]:
    return [8]


def owned_chain(a: list[int32], b: list[int32]) -> Own[list[int32]]:
    # owned return of a chain ending in a fresh call; `a` / `b` are the
    # caller's lists, so the owned slot copies the one selected (the warning)
    return a or b or make()  # tpyc: warning(/copies list\[int32\] into owned storage/)


def literal_last(xs: list[int32], ys: list[int32]) -> Own[list[int32]]:
    # owned return of a chain ending in a literal; a selected `xs` / `ys`
    # is the caller's list, copied into the owned slot (the warning)
    return xs or ys or [9]  # tpyc: warning(/copies list\[int32\] into owned storage/)


def literal_first(xs: list[int32], ys: list[int32]) -> Own[list[int32]]:
    # a fresh operand first: always the one selected; the select's value is
    # still copied into the owned slot, which the warning names
    # (BUGS.md#value-select-fresh-first-copied)
    return [7] or xs or ys  # tpyc: warning(/copies list\[int32\] into owned storage/)


def record_chain(a: C, b: C) -> Own[C]:
    # owned return of a record chain ending in a fresh record; a selected
    # `a` / `b` is the caller's record, copied into the owned slot (the warning)
    return a or b or C(3, True)  # tpyc: warning(/copies C into owned storage/)


class Holder:
    xs: list[int32]

    def __init__(self) -> None:
        self.xs = []

    def set_it(self, a: list[int32], b: list[int32]) -> None:
        # a chain stored into a field, which copies a selected caller's list
        # (the warning)
        self.xs = a or b or [9]  # tpyc: warning(/copies list\[int32\] into field/)


def main() -> None:
    e: list[int32] = []
    f: list[int32] = [1]
    print("chain owned", owned_chain(e, f), owned_chain(e, e))
    print("chain literal", literal_last(e, e), literal_last(e, f), literal_first(e, f))
    print("chain record", record_chain(C(1, False), C(2, False)).tag,
          record_chain(C(1, False), C(2, True)).tag)
    h = Holder()
    h.set_it(e, f)
    print("chain field", h.xs)
    h.set_it(e, e)
    print("chain field literal", h.xs)
