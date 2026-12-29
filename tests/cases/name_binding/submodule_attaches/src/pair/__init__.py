from spare import Tag as tag
from .sub import Box, who
from .count import answer
from .tag import mark
from spare import Tag as tag

sub = Box(1)
count = 1


def held() -> int:
    return sub.n


def bump() -> None:
    global count
    count += 1


def submodule_answer() -> str:
    return who() + answer() + mark()
