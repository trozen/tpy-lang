# `print` of every kind of value that has a text here, `sep` and `end`, and `print` in loops.
from tpy import float32, int8, int16, int64, uint8, uint32, uint64


def values() -> None:
    i: int = 2 ** 70
    a: int8 = -5
    u: uint8 = 200
    s16: int16 = -300
    u32: uint32 = 4000000000
    l: int64 = -9000000000
    q: uint64 = 18000000000000000000
    f = 1.5
    f32: float32 = 0.25
    b = True
    t = "text"
    y = b"by\x00te"
    print(i)
    print(a, u, s16, u32, l, q)
    print(f, f32, 1e300, 1e-7, 2.0, -0.0)
    print(b, not b, u > 2)
    print(t, "literal", "")
    print(y, b"'q'", b"")
    print("multi", 1, 2.5, None is None, b"z", sep="|", end="!\n")


def signs(sep: str, end: str) -> None:
    print("a", 2, True, sep=sep, end=end)
    print("a", 2, sep=sep + "+", end="")
    print(end=end)
    print(sep="unused")
    print()
    print("x", end=end)
    # A written None is the default.
    print("d", 1, sep=None, end=None)
    print("", "", sep="-")
    print("tab\tnew\\ {brace} \"q\" \u017c")


def loops() -> None:
    total = 0
    for i in range(4):
        total += i
        print(i, total, end=" ")
    print()
    k = 0
    while k < 2:
        print("k", k)
        k += 1
    if total > 3: print("big")
    else: print("small")
