from tpy import int64
import ga


def seed() -> int64:
    return 3


def use() -> int64:
    return ga.twice(2)
