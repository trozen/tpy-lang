# What the hygiene macros' expansions reach through macro_deps.
from typing import Final

from tpy import int32


def ten() -> int32:
    return 10


K: Final[int32] = 7
xs: list[int32] = [1, 2]


class C:
    V: Final[int32] = 11

    @staticmethod
    def sm() -> int32:
        return 13

