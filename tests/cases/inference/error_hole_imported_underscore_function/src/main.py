# An imported `_` names what its module exports, here a function `int32`,
# not the builtin type of that name: the annotation's `_` is refused.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from dep import int32 as _


def f(x: _) -> _:  # tpyc: error(/'_' is a module function here, not a type/)
    return x


print(f(7))
