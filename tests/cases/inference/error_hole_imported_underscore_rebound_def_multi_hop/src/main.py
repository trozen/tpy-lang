# The re-export chain stops at the first module binding the name itself, at
# any hop: `_` here is the bridge's function `Renamed`, reached through
# `second`, not the class the bridge's star import bound first nor this
# module's own class of that name.
from __future__ import annotations

from second import Renamed as _


class Renamed:
    pass


def ident(x: _) -> _:  # tpyc: error(/'_' is a module function here, not a type/)
    return x


print(ident(Renamed()))
