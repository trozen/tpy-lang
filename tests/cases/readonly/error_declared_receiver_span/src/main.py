# A readonly value converted to a span runs its `__span__`, which must be
# declared readonly.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import Span, int32, readonly


class Buf:
    xs: list[int32]

    def __init__(self) -> None:
        self.xs = [2]

    @readonly(False)
    def __span__(self) -> Span[readonly[int32]]:
        self.xs.append(3)
        return self.xs


def count(xs: Span[readonly[int32]]) -> int32:
    return len(xs)


def via(b: readonly[Buf]) -> int32:
    return count(b)  # tpyc: error(/Cannot pass readonly\[Buf\] as Span\[readonly\[int32\]\] in argument 'xs': 'Buf.__span__' is declared @readonly\(False\), so it does not run on a readonly receiver/)


print(via(Buf()))
