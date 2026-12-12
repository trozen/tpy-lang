# A resolver call as a parameter default is refused as the written call it
# answers is.
from rq import q_inc


def inc_int(x: int) -> int:
    return x + 1


def f(x: int = q_inc(5)) -> int:  # tpyc: error(/Default parameter value must be a constant expression/)
    return x


print(f())
