# One definition per module-level name: what is NOT a second definition --
# overload sets, the same object imported again, a def after a star import,
# variable rebinding (a method's `global` rebind too), two block defs of one
# name alone (in `if` arms or in `match` arms) -- compiles and runs as CPython.
from typing import overload
from tpy import dispatch, int32
from fixtures import Box, helper
from fixtures import Box  # tpyc: ok
from reexport import Box  # tpyc: ok
from fixtures import *
import part_cycle
import part_lib


# overload set: the stubs and their implementation are one definition.
@overload
def show(x: int) -> str: ...
@overload
def show(x: str) -> str: ...
def show(x: int | str) -> str:  # tpyc: ok
    return f"<{x}>"


# dispatch set: every variant is a member of one definition.
@dispatch
def twice(x: int32) -> int32:
    return x * 2


@dispatch
def twice(x: str) -> str:  # tpyc: ok
    return x + x


# star import, then a def of a name it exports: the star is mute.
def starred() -> str:  # tpyc: ok
    return "local starred"


# variable rebinding is no definition.
count = 1
count = 2  # tpyc: ok


# a method rebinding a module variable through `global` (no `del`, which a
# function cannot apply to a module-level name) writes the module's name.
level = 1


class Levels:
    def raise_to(self, n: int32) -> None:
        global level
        level = n  # tpyc: ok

    class Inner:
        def reset(self) -> None:
            global level
            level = 0  # tpyc: ok


# two defs of one name in the arms of a module-level `if`, and no other
# definition: one definition per path (each called in its own arm).
if count > 5:
    def picked() -> str:
        return "then"
    print("block defs", picked())
else:
    def picked() -> str:  # tpyc: ok
        return "else"
    print("block defs", picked())


# two defs of one name in exclusive `match` arms, each called in its arm.
match count:
    case 2:
        def matched() -> str:
            return "two"
        print("match arms", matched())
    case _:
        def matched() -> str:  # tpyc: ok
            return "other"
        print("match arms", matched())


def main() -> None:
    print("overload", show(1), show("a"))
    print("dispatch", twice(4), twice("ab"))
    b = Box(3)
    print("same import", b.n, helper())
    print("star then def", starred())
    print("variable", count)
    Levels().raise_to(5)
    print("global rebind", level)
    Levels.Inner().reset()
    print("global rebind nested", level)
    part_cycle.main()
    part_lib.main()


main()
