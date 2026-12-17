from callmac import add_call  # tpyc: error(/Protocol type 'Iterator' cannot be used as a return type in 'Task\.__call__'/)
# A quoted nested def a class macro installs as `__call__` is refused as a written method's
# non-yielding Iterator return is (docs/LANGUAGE_FEATURES.md "A function that does not yield
# may not declare a static-protocol return").
from typing import Final, Iterator
from tpy import int32, Own, Fn, dispatch


@add_call
class Task:
    def __init__(self, v: int32) -> None:
        self.v = v


@dispatch
def take(f: Fn[[], int32]) -> Own[Task]:
    return Task(1)


@dispatch
def take(f: Task) -> Own[Task]:
    return Task(2)


# The subject: overload resolution in a constant weighs `Task.__call__` (the
# error lands on the fragment's line 1: BUGS.md#macro-fragment-diag-local-line).
H: Final = hasattr(take(Task(3)), "v")
print(H)
