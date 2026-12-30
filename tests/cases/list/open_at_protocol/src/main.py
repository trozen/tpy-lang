# Passing a number, or a container of numbers, to a parameter that is a
# protocol every number type meets does not decide its type: a later wider
# value still widens it, as at `print`.
from tpy import Stringable, dispatch, readonly
from fixtures import rshow, same_hash, show, text
import part_containers
import part_operators
import part_optional
import part_positions
import part_versions


class Log:
    last: str

    def __init__(self, x: readonly[Stringable]) -> None:
        self.last = str(x)

    def add(self, x: readonly[Stringable]) -> None:
        self.last = self.last + " " + str(x)

    @staticmethod
    def static(x: readonly[Stringable]) -> str:
        return str(x)


def defaulted(x: readonly[Stringable], n: int = 2) -> None:
    print("defaulted", str(x), n)


@dispatch
def pick(x: str) -> None:
    print("pick str", x)


@dispatch
def pick(x: readonly[Stringable]) -> None:
    print("pick any", str(x))


# function, by position and by keyword; a user's protocol; an omitted default
def functions() -> None:
    i = 1  # tpyc: type(int)
    show("position", i)
    show(x=i, tag="keyword")
    rshow("representable", i)
    same_hash("hashable", i)
    print("user protocol", text(i))
    defaulted(i)
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    show("position", i)
    show(x=i, tag="keyword")
    print("user protocol", text(i))
    defaulted(i)


# method, static method, constructor argument
def methods() -> None:
    i = 1  # tpyc: type(int)
    log = Log(i)
    log.add(i)
    print("static", Log.static(i))
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    log.add(i)
    print("methods", log.last)


# `str`, `repr`, `hash`, an f-string and its `!r`
def builtins() -> None:
    i = 1  # tpyc: type(int)
    print("builtins", str(i), repr(i), hash(i) == hash(1), f"{i} {i!r}")
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    print("builtins", str(i), repr(i), f"{i} {i!r}")


def floats() -> None:
    f = 1.5  # tpyc: type(float)
    show("float", f)
    print("float", str(f), repr(f), f"{f}")
    f = 2.5
    show("float", f)


# several versions: the number's type cannot change which one runs
def versions() -> None:
    i = 1  # tpyc: type(int)
    pick(i)
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    pick(i)
    pick("a")


def main() -> None:
    functions()
    methods()
    builtins()
    floats()
    versions()
    part_positions.main()
    part_containers.main()
    part_versions.main()
    part_operators.main()
    part_optional.main()


main()
