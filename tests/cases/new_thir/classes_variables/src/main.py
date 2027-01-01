# Variables of a class, `C.n`: each lives in its class and has its start value before any code
# runs. They are read and changed in a function, a method, a constructor and module code.
from typing import ClassVar, Final
from tpy import *

import counters
import part_order
import part_texts
from counters import Counter, Limits, Names


class Item:
    made: ClassVar[int32] = 0
    LIMIT: Final = 3
    low: ClassVar[int32] = -LIMIT
    label: Final[str] = "item"
    # A whole number that is a float, and one that needs more than 64 bits.
    share: ClassVar[float] = 1
    big: ClassVar[int] = 1 << 70
    HUGE: Final[int] = 1 << 70
    is_open: ClassVar[bool] = False
    # A word that C++ keeps for itself.
    long: ClassVar[int64] = -(2 ** 63)
    n: int32

    def __init__(self, made: int32) -> None:
        # In a constructor, before the fields have their values.
        Item.made += made
        self.n = Item.made

    def bump(self, made: int32) -> int32:
        # In a method, by the class and by the object. The parameter has the same name.
        Item.made += made
        self.n = self.made + Item.LIMIT
        return self.n


def in_function() -> None:
    a = Item(1)
    b = Item(2)
    print("function:", Item.made)
    print("function:", a.n)
    print("function:", b.n)
    print("function:", b.bump(4))
    print("function:", b.n)
    print("function:", a.made)
    Item.made = 40
    print("function:", a.made)
    print("function:", b.made)
    print("function:", Item.low)
    print("function:", a.LIMIT)
    print("function:", Item.label == "item")
    # A text of its own, which starts with the constant.
    text = Item.label + "s"
    text += "!"
    print("function:", text)
    Item.share = a.share / 2
    Item.big += 1
    Item.is_open = not Item.is_open
    print("function:", Item.share)
    print("function:", Item.big)
    huge = Item.HUGE
    huge += 1
    print("function:", huge - Item.HUGE)
    print("function:", Item.HUGE)
    print("function:", Item.is_open)
    print("function:", Item.long)


def label() -> str:
    return Item.label


in_function()
# In module code.
Item.made = 7
item = Item(1)
print("module:", Item.made)
print("module:", item.n)
print("module:", item.made)
print("module:", label())
top = Names.view
print("module:", top + Names.again)
top = Item(1).label
print("module:", top)
# Of a class in another module, which reads and changes it, too.
print("imported:", Counter.count)
print("imported:", counters.Counter.count)
print("imported:", counters.Unmade.step)
print("imported:", Limits.high)
print("imported:", Limits.low)
Counter.count += counters.Unmade.step
counters.up()
# By way of the module, too. The warning is wrong: this is no object
# (BUGS.md#module-qualified-classvar-write-warns).
counters.Counter.count += 1  # tpyc: warning(/via instance/)
print("imported:", counters.up())
print("imported:", Counter.count)
print("imported:", Counter().number)
part_order.main()
part_texts.main()
