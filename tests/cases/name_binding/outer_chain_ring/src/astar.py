# `yname` takes the class back from here, so its star brings nothing new.
from defs import *
from yname import *


def bump(t: TimeoutError) -> None:
    t.v += 1
