# A fresh value at a recursive-union parameter the callee writes is lent as
# an lvalue for the call, also in a conditional operand.
from tpy import int32, Own

type Shrub = int32 | list[Shrub]


def grow(t: Shrub) -> int32:
    if isinstance(t, list):
        t.append(1)
        return len(t)
    return -1


def build() -> Own[Shrub]:
    return [7]


def pick(flag: bool) -> int32:
    return 0 if flag else grow(5)  # tpyc: ok


def main() -> None:
    print("wrapper literal", grow(5))  # tpyc: ok
    print("wrapper call", grow(build()))  # tpyc: ok
    print("wrapper cond", pick(True), pick(False))
    t: Shrub = [1, 2]
    print("wrapper lvalue", grow(t), grow(t))
