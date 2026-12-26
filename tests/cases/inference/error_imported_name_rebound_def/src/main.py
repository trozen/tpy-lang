# An imported name names what its module binds, here the function `Renamed`
# that replaced the class a star import bound under that name: the
# plain-name twin of error_hole_imported_underscore_rebound_def.
from bridge import Renamed
from leaf import Original


def ident(x: Renamed) -> Renamed:  # tpyc: error(/'Renamed' is a module function here, not a type/)
    return x


print(ident(Original()))
