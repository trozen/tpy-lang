# Unpack targets off a narrowed Optional tuple, and a rebind that must not
# forget its first binding's root.
from tpy import Own


def mkt(i: int) -> Own[tuple[str, int]]:
    return (str(i) * 30, i)


def junk() -> int:
    j = [str(i) * 30 for i in range(5, 9)]
    return len(j)


def find(c: bool) -> tuple[str, int] | None:
    if c:
        return ("3" * 30, 3)
    return None


def opt_local(c: bool) -> None:
    r2 = find(c)
    if r2 is not None:
        a, n = r2  # a narrowed Optional tuple local  # tpyc: ok
        a2 = r2[0]
        print("opt_local", a, a2, n)


def opt_param(r: tuple[str, int] | None) -> None:
    if r is not None:
        a, n = r  # tpyc: ok
        a2 = r[0]
        print("opt_param", a, a2, n)


def replace_u(c: bool, c2: bool, pt: tuple[str, int]) -> None:
    if c:
        t = mkt(7)
        k = t[0]
        if c2:
            k, n = pt  # rebind must not forget the first binding's root  # tpyc: ok
    else:
        k = "hi"
    print("replace_u", k, junk())


def replace_s(c: bool, c2: bool, pt: tuple[str, int]) -> None:
    if c:
        t = mkt(8)
        k, n = t  # tpyc: ok
        if c2:
            k = pt[0]
    else:
        k = "hi"
    print("replace_s", k, junk())


def main() -> None:
    opt_local(True)
    opt_param(("o" * 30, 4))
    replace_u(True, False, ("q" * 30, 1))
    replace_s(True, False, ("r" * 30, 1))
