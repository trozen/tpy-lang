# A readonly object passed at an `Fn` slot runs its `__call__`, which must be
# declared readonly: the undecorated spelling of calls/fn_ref_signature_fit.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import Fn, int32, int64, readonly


class Scale:
    k: int64

    def __init__(self, k: int64) -> None:
        self.k = k

    def __call__(self, x: int32) -> int64:
        return x * self.k


def call32(f: Fn[[int32], int64], x: int32) -> int64:
    return f(x)


def ro_scale(o: readonly[Scale]) -> int64:
    return call32(o, 5)  # tpyc: error(/'Scale' cannot be passed as Fn\[\[int32\], int64\] in argument 'f': 'Scale.__call__' is not declared readonly -- if it does not write self, mark it '@readonly'/)


def main() -> None:
    print(ro_scale(Scale(2)))


main()
