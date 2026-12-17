# A readonly list bound to a local declared a mutable Span is refused; the
# hint names `Span[readonly[int32]]`.
from tpy import Span, int32, readonly


def f(xs: readonly[list[int32]]) -> None:
    s: Span[int32] = xs  # tpyc: error(/Cannot pass readonly\[list\[int32\]\] as mutable Span\[int32\] in variable 's' -- declare it 'Span\[readonly\[int32\]\]' or drop the annotation/)
    print(s[0])


f([4])
