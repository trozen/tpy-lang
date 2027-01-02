# `__del__` runs once for each object, where C++ ends it. Here one object at a time, so that CPython
# ends it at the same moment.
from tpy import *
from part_classes import classes
from part_modules import modules
from part_placeholder import placeholder
from part_places import places


class Ends:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __del__(self) -> None:
        print("end", self.name)


def local() -> None:
    e = Ends("of a local")
    print("local", e.name)


def block(c: bool) -> None:
    if c:
        # Ends with the block, which is all that is left of the function.
        e = Ends("of a block")
        print("block", e.name)


def rounds() -> None:
    for i in range(2):
        # One in each round.
        e = Ends("of a round")
        print("round", i)


# It has no `__del__` and ends what is in it.
class Holder:
    e: Ends
    n: int32

    def __init__(self, e: Own[Ends]) -> None:
        self.e = e
        self.n = 1


def in_a_field() -> None:
    h = Holder(Ends("of a field"))
    print("field", h.e.name)
    # The old one ends here, once the new one is made.
    h.e = Ends("of a field again")
    print("field", h.e.name)


def into_a_field() -> None:
    e = Ends("moved into a field")
    # The object goes on in `h`: the variable it leaves ends nothing.
    h = Holder(e)
    print("moved", h.n)


def takes(e: Own[Ends]) -> int32:
    print("takes", e.name)
    return 1


def passes_on(e: Own[Ends]) -> None:
    # Goes on in `h` and ends with it. What came in ends nothing.
    h = Holder(e)
    print("passes on", h.e.name)


def made(name: str) -> Own[Ends]:
    e = Ends(name)
    print("made", e.name)
    return e


def handed_over() -> None:
    e = made("given")
    takes(e)


def look(e: Ends) -> int32:
    return len(e.name)


def without_a_name() -> None:
    # Of each of these the object ends with its statement.
    Ends("of a statement")
    n = look(Ends("of an argument"))
    print("looked", n)
    made("that nobody wants")
    takes(Ends("that is taken"))
    print("no name", n)


class Late:
    e: Ends
    n: int32

    def __init__(self) -> None:
        print("late", "starts")
        # The field is there before its object. What it holds till then ends nothing.
        self.e = Ends("of a field set late")
        self.n = 2


def set_late() -> None:
    a = Late()
    print("late", a.n)


def either(c: bool) -> None:
    # The variable is there before its object.
    if c:
        e = Ends("of one arm")
    else:
        e = Ends("of the other arm")
    print("either", e.name)


LAST = "nothing, long enough for the heap"


class Tells:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __del__(self) -> None:
        global LAST
        LAST = self.name


def tells() -> None:
    s = LAST
    # Its end changes a variable of the module, so `s` is a copy.
    Tells("told, long enough for the heap")
    print("tells", s)
    print("tells", LAST)


OF_MODULE = Ends("of the module")
# Ends with its statement, as in a function.
Ends("of a statement of the module")


def main() -> None:
    local()
    block(True)
    rounds()
    in_a_field()
    into_a_field()
    passes_on(Ends("passed on"))
    handed_over()
    without_a_name()
    set_late()
    either(True)
    either(False)
    classes()
    places()
    placeholder()
    tells()
    modules()
    print("main", OF_MODULE.name)


main()
