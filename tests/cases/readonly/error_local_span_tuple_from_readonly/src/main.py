# A readonly list bound to a mutable Span tuple element is refused; the hint
# names the per-element spelling that binds (`readonly[...]` misses a span's).
from tpy import Span, int32, readonly


def f(xs: readonly[list[int32]]) -> None:
    t: tuple[Span[int32], int32] = (xs, 1)  # tpyc: error(/Cannot pass readonly\[list\[int32\]\] as mutable Span\[int32\] in variable 't' \(tuple element 0\) -- declare it 'tuple\[Span\[readonly\[int32\]\], int32\]'$/)
    print(t[1])


f([4])
