# A quoted nested def a class macro installs as `__call__` is a method,
# also when a constant's overload resolution weighs it first.
from typing import Final
from tpy import int32, Own, Fn, dispatch
from genmac import add_call


@add_call
class Task:  # tpyc: ok
    def __init__(self, v: int32) -> None:
        self.v = v


class TaskTwin:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __call__(self) -> int32:
        return 40


class Other:
    pass


@dispatch
def take(f: Fn[[], int32]) -> Own[Other]:
    return Other()


@dispatch
def take(f: Task) -> Own[Task]:
    return Task(2)


@dispatch
def take_twin(f: Fn[[], int32]) -> Own[Other]:
    return Other()


@dispatch
def take_twin(f: TaskTwin) -> Own[TaskTwin]:
    return TaskTwin(2)


# The subject: the constant's dispatch reaches `Task.__call__`.
H: Final = hasattr(take(Task(3)), "v")
H_TWIN: Final = hasattr(take_twin(TaskTwin(3)), "v")


def main() -> None:
    task = Task(1)
    print("call_macro_final", H, task())
    twin = TaskTwin(1)
    print("call_twin_final", H_TWIN, twin())
