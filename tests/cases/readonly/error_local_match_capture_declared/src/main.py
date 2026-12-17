# A match capture into a local declared readonly has no lowering and is
# refused; capture a fresh name and assign it (LANGUAGE_FEATURES "Readonly
# locals", BUGS.md#match-capture-into-declared-readonly-local).
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(v: A) -> None:
    s: readonly[A] | None = None
    match v:
        case A() as s:  # tpyc: error(/match capture 's' cannot bind 's' declared 'readonly\[A\] \| None'/)
            print(s.n)


f(A(1))
