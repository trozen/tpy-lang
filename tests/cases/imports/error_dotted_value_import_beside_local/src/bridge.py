# Binds a class by a star import and then rebinds its name to a function, so
# the module attribute is the function.
from tpy import int32
from leaf import *


def Renamed() -> int32:
    return 1
