# The same conversions in a closure, at module level and in `try` / `finally`,
# and the warning an overridden method gives when its object is passed as a base.
from tpy import int32


def text(v: int | None) -> str:
    return "none" if v is None else str(v)


def closure(p: int32 | None) -> None:
    def inner() -> None:
        print("closure", text(p))  # tpyc: ok
    inner()


def narrow(c: bool) -> int32 | None:
    return 7 if c else None


# module level: a global of the wider type, and one passed on
wide: int | None = narrow(True)  # tpyc: ok
small = narrow(False)
print("module", text(wide), text(small))  # tpyc: ok


def guarded(p: int32 | None, q: int32 | None) -> None:
    v: int | None = None
    try:
        v = p  # tpyc: ok
        print("try", text(v))
        if p is None:
            raise ValueError("none")
    except ValueError:
        v = q  # tpyc: ok
        print("except", text(v))
    finally:
        print("finally", text(q))  # tpyc: ok


class A:
    n: int32

    def __init__(self, n: int32):
        self.n = n

    def who(self) -> int32:
        return self.n


class B(A):
    def who(self) -> int32:
        return self.n


def ask_plain(v: A) -> int32:
    return v.who()


def ask(v: A | None) -> int32:
    return -1 if v is None else v.who()


# the callee calls `A.who`, as for the plain `B` beside it
def overridden(b: B, p: B | None) -> None:
    print("plain", ask_plain(b))  # tpyc: warning(/'B' passed as 'A': calls through 'v' run 'A.who'/)
    print("optional", ask(p))  # tpyc: warning(/'B' passed as 'A': calls through 'v' run 'A.who'/)


def main() -> None:
    closure(7)
    closure(None)
    guarded(1, 2)
    guarded(None, 2)
    overridden(B(1), B(2))
    overridden(B(1), None)
