# A step that turns out to be 0 is a ValueError once start, stop and step have run, before
# the first round and also where there would be none.
from tpy import *


def say(n: int32) -> int32:
    print(n)
    return n


def loop(a: int32, b: int32, c: int32):
    for i in range(say(a), say(b), say(c)):
        print(i)


loop(1, 4, 2)
loop(5, 5, 0)
print(9)
