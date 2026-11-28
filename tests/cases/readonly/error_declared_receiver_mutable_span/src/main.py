# A readonly list at a mutable `Span[int32]` parameter is refused, and the
# remedy names the readonly span to declare.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import Span, int32, readonly


def fill(xs: Span[int32]) -> None:
    xs[0] = 1


def use(xs: readonly[list[int32]]) -> None:
    fill(xs)  # tpyc: error(/Cannot pass readonly\[list\[int32\]\] as mutable Span\[int32\] in argument 'xs' -- declare the parameter 'Span\[readonly\[int32\]\]'/)


use([0])
