# ctx.first_param at a leading `*args`, and under a whole-function
# `@readonly` as its `readonly[...]` twin.
from tpy import int32, readonly
from tmac import first_name, first_type


class Item:
    n: int32

    def __init__(self) -> None:
        self.n = 1


def packed(*args: int32) -> str:
    # a leading `*args` is the first declared parameter
    return first_name()  # tpyc: ok


@readonly
def first_whole(k: Item) -> str:
    # first_param under `@readonly` reads as its `readonly[...]` twin
    return first_type()  # tpyc: ok


def first_spelled(k: readonly[Item]) -> str:
    return first_type()  # tpyc: ok


def main() -> None:
    print("review first pack", packed(1))
    print("review first readonly", first_whole(Item()), first_spelled(Item()))
