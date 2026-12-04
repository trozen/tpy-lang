# Imports a class under a name its own later `def` rebinds: the module
# exports the function under that name, not the class.
from leaf import Original as Renamed


def Renamed() -> int:
    return 3
