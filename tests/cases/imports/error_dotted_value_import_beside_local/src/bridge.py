# Imports a class and then rebinds its name to a function, so the module
# attribute is the function.
from tpy import int32
from leaf import Original as Renamed


def Renamed() -> int32:
    return 1
