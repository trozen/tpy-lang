# Imported classes named like builtin factories: `X()` at an annotated
# slot builds the imported class.
from shapes import Array, Ptr, Range, Span, list


def main() -> None:
    r: Range = Range()  # tpyc: ok
    xs: list = list()  # tpyc: ok
    s: Span = Span()  # tpyc: ok
    a: Array = Array()  # tpyc: ok
    p: Ptr = Ptr()  # tpyc: ok
    r.v += 10
    xs.v += 10
    s.v += 10
    a.v += 10
    p.v += 10
    print("imported:", r.v, xs.v, s.v, a.v, p.v)
