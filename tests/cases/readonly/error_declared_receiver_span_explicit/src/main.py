# The explicit `b.__span__()` on a readonly value is refused as the span
# conversion is: `__span__` is not declared readonly.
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


def via(b: readonly[Buf]) -> int32:
    return len(b.__span__())  # tpyc: error(/Cannot call non-readonly method '__span__' on readonly reference: 'Buf.__span__' is declared @readonly\(False\)/)


print(via(Buf()))
