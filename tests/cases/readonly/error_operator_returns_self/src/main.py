# An operator's `self` is readonly, so returning it at a plain return type is
# refused where it is returned; the message says why `self` is readonly and
# what to declare.
from tpy import int32


class Acc:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def __add__(self, o: "Acc") -> "Acc":
        return self  # tpyc: error(/Cannot return readonly\[Acc\] at mutable return type 'Acc': '__add__' is implicitly readonly; declare the return as 'readonly\[Acc\]'/)


def main() -> None:
    c = Acc() + Acc()
    print(c.n)


main()
