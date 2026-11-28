# `await` of a readonly awaitable is refused, its `__poll__` declared readonly
# or not: the frame's sub-awaitable slot has no readonly form yet.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import Own, int32, readonly
from tpy.coro import Awaitable, Poll, Waker, poll_ready


class Ready(Awaitable[int32]):
    value: int32

    def __init__(self, value: int32) -> None:
        self.value = value

    @readonly
    def __poll__(self, waker: Waker) -> Own[Poll[int32]]:
        return poll_ready(self.value)


async def use(x: readonly[Ready]) -> int32:
    return await x  # tpyc: error(/await operand must be a direct call to an async def/)


print(1)
