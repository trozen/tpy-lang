# `bname` takes the class back from here, so its star brings nothing new.
from defs import *
from bname import *


def bump(t: TimeoutError) -> None:
    t.v += 1
