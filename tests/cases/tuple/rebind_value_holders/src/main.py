# A tuple or union loop variable holding only values takes its own copy when
# its body rebinds it, so the rebind never writes the container's element.
from tpy import int32


# loop variable: a tuple of values, rebound; the list's element is unchanged.
def tuple_loop(xs: list[tuple[int32, str]]) -> None:
    for t in xs:
        t = (t[0] + 1, "z")  # tpyc: ok
        print("tuple-loop", t[0], t[1])
    print("tuple-loop-source", xs[0][0], xs[0][1])


# loop variable: a union of values, rebound; the list keeps its element.
def union_loop(xs: list[int32 | str]) -> None:
    for u in xs:
        u = 7  # tpyc: ok
        print("union-loop", u)
    print("union-loop-source", len(xs), xs.count("q"))


def main() -> None:
    tuple_loop([(1, "a")])
    union_loop(["q", 1])


main()
