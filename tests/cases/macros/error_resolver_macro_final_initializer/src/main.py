# A resolver call in a Final initializer is a call, refused as the written
# call it answers is.
from typing import Final

from rq import q_target


def target(x: int) -> int:
    return x + 1


X: Final = q_target(5)  # tpyc: error(/Final variable 'X' requires a compile-time constant initializer/)
print(X)
