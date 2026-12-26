# An imported `_` names what its module binds, here the function `Renamed`
# that replaced the class a star import bound under that name: `_` is no
# type, as a call `_()` and `isinstance(x, _)` see it. (LANGUAGE_FEATURES
# "`_` wildcard type arguments")
from bridge import Renamed as _
from leaf import Original


def ident(x: _) -> _:  # tpyc: error(/'_' is a module function here, not a type/)
    return x


print(ident(Original()))
