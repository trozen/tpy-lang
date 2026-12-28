# `return show(n)` of a macro whose block has no result, in a function that
# returns a value: refused as `return f(n)` of a function returning nothing.
from bm import show


def last(n: int) -> int:
    return show(n)  # tpyc: error(/call macro 'show' gives no value to return/)


print(last(1))
