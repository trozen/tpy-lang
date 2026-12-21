# Binds the class `Renamed` by a star import, then rebinds the name by its
# own `def`: the module exports the function under that name, not the class.
from leaf import *


def Renamed() -> int:
    return 3
