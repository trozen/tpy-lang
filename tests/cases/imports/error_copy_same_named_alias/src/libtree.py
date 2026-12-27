# A recursive alias that may hold an object that cannot be copied.
from __future__ import annotations
from tpy import nocopy


@nocopy
class Item:
    pass


type Tree[T] = Item | list[Tree[T]]
