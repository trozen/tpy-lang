# More places where an object ends: in a method and a constructor, in a condition, and where a loop or
# a function is left early.
from tpy import *


class Ends:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __del__(self) -> None:
        print("end", self.name)


def look(e: Ends) -> int32:
    return len(e.name)


class Box:
    e: Ends
    n: int32

    def __init__(self) -> None:
        # Ends with the constructor, the field with its object.
        t = Ends("of a local of a constructor")
        print("constructor", t.name)
        self.e = Ends("of a field")
        self.n = look(t)

    def local(self) -> int32:
        t = Ends("of a local of a method")
        return self.n + look(t)

    def replaced(self) -> None:
        # The old one ends here.
        self.e = Ends("of a field again")
        print("method", self.e.name)


def methods() -> None:
    b = Box()
    n = b.local()
    print("method", n)
    b.replaced()


def conditions() -> None:
    # Ends with the condition, before what depends on it runs.
    if look(Ends("of an if")) > 3:
        print("if")
    i = 9
    # One for each time it is tested, the last one too.
    while look(Ends("of a while")) > i:
        print("while", i)
        i += 1


def left(c: bool) -> int32:
    e = Ends("of a function")
    if c:
        # It ends here, after the value is there.
        return look(e)
    print("left", "late")
    return 0


def stopped() -> None:
    for i in range(3):
        e = Ends("of a round")
        if i == 1:
            # The object of this round ends, and there is no other.
            break
        print("stopped", i)


def places() -> None:
    methods()
    conditions()
    n = left(True)
    print("left", n)
    n = left(False)
    print("left", n)
    stopped()
