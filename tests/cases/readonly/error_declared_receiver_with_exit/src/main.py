# `with` on a readonly manager runs its `__exit__` too: an undeclared
# `__exit__` beside a declared `__enter__` is refused.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import int32, readonly


class Guard:
    def __init__(self) -> None:
        pass

    @readonly
    def __enter__(self) -> int32:
        return 5

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        pass


def use(g: readonly[Guard]) -> None:
    with g as v:  # tpyc: error(/Cannot call non-readonly method '__exit__' on readonly reference: 'Guard.__exit__' is not declared readonly/)
        print(v)


use(Guard())
