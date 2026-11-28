# `with` on a readonly manager runs its `__enter__` / `__exit__`, which must
# be declared readonly.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import int32, readonly


class Guard:
    def __init__(self) -> None:
        pass

    def __enter__(self) -> int32:
        return 5

    @readonly
    def __exit__(self, exc_type, exc_value, traceback) -> None:
        pass


def use(g: readonly[Guard]) -> None:
    with g as v:  # tpyc: error(/Cannot call non-readonly method '__enter__' on readonly reference: 'Guard.__enter__' is not declared readonly/)
        print(v)


use(Guard())
