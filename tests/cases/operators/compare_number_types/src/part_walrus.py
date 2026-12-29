# A walrus over a constant compares as the constant, on either side and in a
# tuple or a literal looked up in; the name it binds has the constant's type.
from tpy import float32, int32, int64, uint32


def operators(u: uint32, x: float, y: float32) -> None:
    print("right", u == (a := 2))  # tpyc: settled(2: int32)
    print(a)
    print("left", (b := 3) < u)  # tpyc: settled(3: int32)
    print(b)
    print("float", x > (c := 4), (d := 0.5) < y)  # tpyc: ok
    print(c, d)
    print("both", (e := 6) > 0)  # tpyc: ok
    print(e)


def inside(u: uint32, n: int64) -> None:
    print("tuple", (u, 1) == ((a := 2), 1))  # tpyc: ok
    print(a)
    # First, so it always runs: BUGS.md#tuple-membership-skips-elements.
    print("tuple literal", u in ((b := 2), 1))  # tpyc: ok
    print(b)
    print("list literal", u in [1, (c := 2)])  # tpyc: ok
    print(c)
    print("set literal", u in {1, (d := 2)})  # tpyc: ok
    print(d)
    print("needle", (e := 2) in [u, 5], (f := 2) in (n, 5))  # tpyc: ok
    print(e, f)


# A walrus over a variable has the variable's type.
def over_a_variable(n: int64, u: uint32) -> None:
    print("variable", (a := n) < u, u > (b := n))  # tpyc: ok
    print(a, b)


def main() -> None:
    operators(2, 4.5, 4.5)
    operators(4294967295, 2.0, 6.0)
    inside(2, 2)
    inside(4294967295, -1)
    over_a_variable(-1, 4294967295)
