# A resolver reads an operand of an open type, a module-qualified generic
# call typed by its slot, and a call macro expands to a resolver; answers
# whose callee has a per-call parameter default.
from tpy import Own, ValueType, int32
from rq import q_get, q_put, q_target, q_timer, q_yes
from rqm import forward
import helpers


def known[T](x: T) -> int:
    return 1


def unknown[T](x: T) -> int:
    return 2


def run[T](x: T) -> int:
    # `x: T` has a type to read
    return q_yes(x)  # tpyc: ok


class Box:
    # the resolver's target only reads the owned list (warned as unconsumed)
    def put(self, v: Own[list[int]]) -> int:  # tpyc: warning(/param 'v' is never consumed/)
        return len(v)


def target(x: int) -> int:
    return x + 2


def hidden_alias(n: int) -> int:
    # the committed call reaches `target` through a module binding the
    # program never writes
    return q_target(3) + n  # tpyc: ok


class Dur(ValueType):
    def __init__(self, ms: int32) -> None:
        self.ms = ms


class Timer:
    def __init__(self, n: int32, d: Dur = Dur(20)) -> None:
        self.n = n
        self.d = d

    def get(self, extra: Dur = Dur(3)) -> int32:
        return self.d.ms + extra.ms


def timer(n: int32, d: Dur = Dur(5)) -> Own[Timer]:
    return Timer(n, d)


def defaults() -> None:
    Dur = 0  # a caller local spelled like the default's class
    # the answered function and method each fill their omitted default
    t = q_timer(1)  # tpyc: ok
    print("per-call defaults", t.d.ms, q_get(t), Dur)  # tpyc: ok


def main() -> None:
    print("open type", run(3))
    b = Box()
    # `helpers.make_empty()` is typed by the parameter it lands in
    print("qualified slot typed", q_put(b, helpers.make_empty()))  # tpyc: ok
    print("macro to resolver", forward(3))  # tpyc: ok
    print("hidden alias", hidden_alias(100))
    defaults()
