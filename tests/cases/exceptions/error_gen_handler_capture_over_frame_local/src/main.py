# A generator's `except ... as x` over a frame local `x` has no lowering yet
# (BUGS.md#frame-handler-capture-over-frame-local-rejects).
from typing import Iterator


def g(k: int) -> Iterator[int]:  # tpyc: error(/res.handler_binding/)
    try:
        if k == 1:
            raise ValueError("a")
        yield 0
    except ValueError as x:
        yield -1
        return
    else:
        x = 2
    yield x


print(list(g(0)), list(g(1)))
