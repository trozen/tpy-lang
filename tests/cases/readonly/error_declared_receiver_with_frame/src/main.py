# A readonly manager in a `with` inside a generator is refused, its dunders
# declared readonly or not: the frame's manager slot has no readonly form yet
# (BUGS.md#readonly-frame-manager-not-a-record-message).
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Iterator
from tpy import int32, readonly


class Guard:
    def __init__(self) -> None:
        pass

    @readonly
    def __enter__(self) -> int32:
        return 5

    @readonly
    def __exit__(self, exc_type, exc_value, traceback) -> None:
        pass


def gen(g: readonly[Guard]) -> Iterator[int32]:
    with g as v:  # tpyc: error(/Type 'readonly\[Guard\]' cannot be used as a context manager/)
        yield v


for x in gen(Guard()):
    print(x)
