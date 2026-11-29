# A list borrowed from a field, printed after the field may have been
# replaced in place: MIR warns, as sema does (TPy would print the new list,
# CPython the old one).
from tpy import int32


class Holder:
    items: list[int32]

    def __init__(self) -> None:
        self.items = [1, 2, 3]


# borrowed: the replacement sits behind a guard false here
def borrowed(h: Holder, swap: bool) -> None:  # tpyc: mir(conflict /replacement/)
    v = h.items
    if swap:
        h.items = [4, 5]  # tpyc: warning(/Mutation of 'h.items' while borrowed/) warning(/'v' still refers to it and sees the new value/)
    print("borrowed:", v)


# unchanged: the field is never replaced: silent
def unchanged(h: Holder) -> None:  # tpyc: mir(covered)
    v = h.items
    print("unchanged:", v)  # tpyc: ok


def main() -> None:
    h = Holder()
    borrowed(h, False)
    unchanged(h)
