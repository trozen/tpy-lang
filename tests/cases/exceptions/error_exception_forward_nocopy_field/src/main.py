# docs/LANGUAGE_FEATURES.md "Nocopy propagation": an exception class must be
# copyable, so one holding a field whose class is non-copyable only through a
# field of its own, defined LATER (Mid, after Failed), is refused.
from tpy import Own, nocopy


@nocopy
class Res:
    def __init__(self, v: int) -> None:
        self.v = v


class Failed(Exception):  # tpyc: error(/Exception class 'Failed' cannot be copied: field 'm' holds non-copyable 'Mid'; exceptions must be copyable/)
    def __init__(self, m: Own["Mid"]) -> None:
        self.m = m


class Mid:
    def __init__(self, r: Own[Res]) -> None:
        self.r = r


def main() -> None:
    try:
        raise Failed(Mid(Res(1)))
    except Failed as e:
        print(e.m.r.v)


main()
