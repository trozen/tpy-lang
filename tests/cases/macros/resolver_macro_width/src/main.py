# A resolver sees a number operand's width as far as the program has
# settled it at the call (the read fixes it): int64 after an int64 store, a
# float literal's float, the default int otherwise.
from tpy import int32, int64
from rq import q_name, q_narrow


def name_int32(x: int32) -> str:
    return "int32"


def name_int64(x: int64) -> str:
    return "int64"


def name_float(x: float) -> str:
    return "float"


def take32(x: int32) -> int32:
    return x + 1


def main() -> None:
    x = 0
    x = int64(5)
    # int64, from the earlier store
    print("int64", q_name(x))  # tpyc: ok
    y = 1.5
    # float
    print("float", q_name(y))  # tpyc: ok
    k = 0
    # the default int, settled here
    print("default", q_name(k), q_narrow(k))  # tpyc: ok


main()
