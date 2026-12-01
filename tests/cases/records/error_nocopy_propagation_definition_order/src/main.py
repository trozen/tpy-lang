# The @nocopy propagation rule (docs/LANGUAGE_FEATURES.md "Nocopy propagation"):
# a class holding a non-copyable field is non-copyable, also when the field's
# class is defined LATER in the module (here Mid, after Holder).
from tpy import Own, copy, nocopy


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


def main() -> None:
    h = Holder(Mid(Res(1)))
    c = copy(h)  # tpyc: error(/Cannot copy non-copyable type 'Holder' \(field 'm' has non-copyable type 'Mid'\)/)
    print(c.m.r.v)


main()
