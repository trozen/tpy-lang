# hasattr folds over a receiver built by a user call or operator, in a Final and a ClassVar,
# without running it (BUGS.md#hasattr-fold-drops-receiver-effects).
from typing import ClassVar, Final, Iterator
from tpy import Fn, Own, ValueType, dispatch, int32
from taskmod import RemoteTask


class Box(ValueType):
    v: int
    def __init__(self) -> None:
        self.v = 1

    def __add__(self, other: "Box") -> "Box":
        return Box()


def make() -> Box:
    return Box()


A: Final = hasattr(make(), "v")  # receiver from a user call
B: Final = hasattr(Box() + Box(), "v")  # receiver from a user operator dunder
C: Final = int32(2) + 1  # operator over a conversion


class Task:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __call__(self) -> Iterator[int32]:
        yield self.v


@dispatch
def take(f: Fn[[], int32]) -> Own[Task]:
    return Task(1)


@dispatch
def take(f: Task) -> Own[Task]:
    return Task(2)


@dispatch
def take_remote(f: Fn[[], int32]) -> Own[RemoteTask]:
    return RemoteTask(1)


@dispatch
def take_remote(f: RemoteTask) -> Own[RemoteTask]:
    return RemoteTask(2)


# A @dispatch call whose candidates include a class with a generator `__call__`.
D: Final = hasattr(take(Task(3)), "v")  # tpyc: ok
# The same, the class imported.
E: Final = hasattr(take_remote(RemoteTask(3)), "v")  # tpyc: ok


class Holder:
    # ClassVar: the same receiver from a user call.
    K: ClassVar = hasattr(make(), "v")  # tpyc: ok

    def __init__(self) -> None:
        pass


def main() -> None:
    print("call", A)
    print("operator", B)
    print("conversion", C)
    print("classvar", Holder.K)
    print("dispatch_local", D)
    print("dispatch_imported", E)


main()
