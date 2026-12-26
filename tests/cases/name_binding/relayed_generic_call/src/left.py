# An import cycle with `right`, which supplies the generics by a star.
from right import *


def built() -> int32:
    a = Array[int32, 3]()
    a[0] = 2
    b = Buf[int32, 4](8)
    return a[0] + b.items[0] + fns[1](3) + cells[1].bump()
