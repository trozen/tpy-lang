# Lists that take a narrower Optional than they hold, through the list methods
# and `+=`: each element widens, None included, as the plain number does.
from tpy import float32, int32, int64


def text(v: int64 | None) -> str:
    return "none" if v is None else str(v)


# a list the program does not annotate holds the type it was built of
def grown(q: int64 | None, p: int32 | None) -> None:
    xs = [q]
    xs.append(p)  # tpyc: ok
    xs.extend([p, p])  # tpyc: ok
    ys = [p]
    xs.extend(ys)  # tpyc: ok
    xs += ys  # tpyc: ok
    print("grown", [text(x) for x in xs])


# a declared list, the plain twin beside it
def extended(src: list[int32 | None], plain: list[int32]) -> None:
    dst: list[int64 | None] = [5000000000]
    dst.extend(src)  # tpyc: ok
    dst += src  # tpyc: ok
    print("extend", [text(x) for x in dst])
    dst_plain: list[int64] = [5000000000]
    dst_plain.extend(plain)  # tpyc: ok
    dst_plain += plain  # tpyc: ok
    print("extend plain", dst_plain)


# a float widens into a float
def floats(q: float | None, g: float32 | None) -> None:
    xs = [q]
    xs.append(g)  # tpyc: ok
    xs.extend([g])  # tpyc: ok
    print("floats", ["none" if x is None else str(x) for x in xs])


# a list written in the call widens there, wherever in the argument it is
def one(xs: list[int64 | None]) -> str:
    return text(xs[0])


def rows(xss: list[list[int64 | None]]) -> str:
    return text(xss[0][0])


def maybe(xs: list[int64 | None] | None) -> int32:
    return -1 if xs is None else len(xs)


def written(p: int32 | None, c: bool) -> None:
    print("written", one([p]), rows([[p]]))  # tpyc: ok
    print("written", maybe([p]), one([p] if c else [p, p]))  # tpyc: ok


# a row held by a name is passed where its own type is expected
def held(p: int32 | None) -> None:
    xss = [[p]]
    grow(xss[0])  # tpyc: ok
    print("held", len(xss[0]))


def grow(xs: list[int32 | None]) -> None:
    xs.append(None)


def main() -> None:
    grown(5000000000, 7)
    grown(None, None)
    extended([7, None], [7, 8])
    floats(0.5, 0.25)
    floats(0.5, None)
    written(7, True)
    written(None, False)
    held(7)
