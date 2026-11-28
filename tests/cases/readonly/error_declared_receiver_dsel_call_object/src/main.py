# Every variant takes the readonly Task only at an Fn parameter, which its
# undeclared __call__ cannot run at: no variant matches, and the refusal is
# the plain no-match message.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import Fn, dispatch, int32, readonly


class Task:
    def __call__(self, n: int32) -> int32:
        return n


@dispatch
def choose(f: Fn[[int32], int32], v: int32) -> int32:
    return f(v)


@dispatch
def choose(f: Fn[[int32], int32], v: float) -> int32:
    return 2


def run(t: readonly[Task]) -> None:
    print(choose(t, 3))  # tpyc: error(/No matching overload for 'choose' with argument types \(readonly\[Task\], int\)$/)


run(Task())
