# Uses a generic recursive alias only in its signatures: an importer that
# calls these never names the alias, yet renders it.
from tpy import Own, int32
from shapes import GTree


def make() -> Own[GTree[int32]]:
    return 7


def consume(x: GTree[int32]) -> int32:
    match x:
        case list() as branches:
            return len(branches)
        case _:
            return 1


def pair() -> tuple[Own[GTree[int32]], int32]:
    return (7, 2)
