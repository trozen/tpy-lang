# A module that binds an alias by a star import and then declares its own of
# the same name: its declaration is its own, the imported one keeps its body.
from tpy import float32
from shapes import *

type Wide = float32


def narrow(x: Wide) -> Wide:
    return x
