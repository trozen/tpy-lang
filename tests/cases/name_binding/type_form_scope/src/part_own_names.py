# The module's own class and enums named like a type form and like builtins,
# as parameter, local, field and return types; and a loop variable below a
# function, which leaves the type forms of its body alone.
from enum import Enum
from tpy import int32


class Literal:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class TextIO(Enum):
    READ = 0
    WRITE = 1


class TimeoutError(Enum):
    SHORT = 0
    LONG = 1


class Holder:
    word: Literal

    def __init__(self, v: int32) -> None:
        self.word = Literal(v)


def bump(x: Literal) -> None:
    x.v += 1


def other(t: TextIO) -> TextIO:
    held: TextIO = t
    return TextIO.WRITE if held == TextIO.READ else TextIO.READ


def is_long(t: TimeoutError) -> bool:
    return t == TimeoutError.LONG


def first() -> int32:
    t: tuple[int32, int32] = (7, 2)
    return t[0]


for tuple in [1]:
    pass


def main() -> None:
    h = Holder(1)
    word = h.word
    bump(word)
    print("own class Literal:", h.word.v)
    print("own enum over a builtin:", other(TextIO.READ).name, is_long(TimeoutError.LONG))
    print("loop variable below a body:", first())
