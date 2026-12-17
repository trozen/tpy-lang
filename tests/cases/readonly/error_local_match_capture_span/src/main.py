# A readonly span captured by a match into a local declared a mutable span is
# refused at the capture, as the assignment is.
from tpy import Span, int32, readonly


class Holder:
    s: Span[readonly[int32]]

    def __init__(self, s: Span[readonly[int32]]) -> None:
        self.s = s


def f(h: Holder, ms: Span[int32]) -> None:
    s: Span[int32] = ms
    match h:
        case Holder(s=s):  # tpyc: error(/Type mismatch in variable 's': expected Span\[int32\], got Span\[readonly\[int32\]\]/)
            s[0] = 99


def main() -> None:
    xs = [1, 2]
    f(Holder(xs), xs)
    print(xs[0])


main()
