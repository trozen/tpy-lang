# What several parts use.
from tpy import *


def large(k: int32) -> int:
    # Above 2**64, so that it does not stand in the variable itself.
    return int(100000000000000000000) + k


def say(n: int) -> int:
    print(n)
    return n
