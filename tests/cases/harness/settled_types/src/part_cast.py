# A literal under `cast`: it takes the number type of the slot the cast's
# value enters; where the slot names none, the type of the outermost cast.
from typing import Any, cast
from tpy import int8, int64


def show(x: Any) -> None:
    print("c_arg", x)


def boxed_result() -> Any:
    return 60  # tpyc: settled(60: int)


def slots(a: int64, i8: int8) -> None:
    # a number slot decides
    y: int64 = cast(int8, 73)  # tpyc: settled(73: int64)
    t: tuple[int64, int64] = (cast(int8, 33), i8)  # tpyc: settled(33: int64)
    # a parameter inferred from the cast
    print("c_infer", max(cast(int64, 17), a), min(cast(int8, 18), i8))  # tpyc: settled(17: int64) settled(18: int8)
    print("c_calc", pow(cast(int64, 3), 2), divmod(cast(int64, 20), a))  # tpyc: settled(3: int64) settled(20: int64)
    # a range bound, in a loop and in a comprehension
    for i in range(cast(int64, 1)):  # tpyc: settled(1: int64)
        print("c_loop", i)
    print("c_comp", [x for x in range(cast(int64, 4))])  # tpyc: settled(4: int64)
    # a constructor's and a protocol parameter
    print("c_ctor", str(cast(int64, 16)), repr(cast(int64, 19)))  # tpyc: settled(16: int64) settled(19: int64)
    # print's argument takes the cast's type, as str()'s does; a position that
    # reads the bare token leaves it
    print("c_token", cast(int64, 46), f"{cast(int64, 47)}", cast(int64, cast(int8, 21)))  # tpyc: settled(46: int64) settled(47: int32) settled(21: int64)
    print("c_slots", y, t)


def boxes(c: bool) -> None:
    # an int literal boxed into Any is an int, a cast one the cast's type
    a: Any = 42  # tpyc: settled(42: int)
    b: Any = cast(int8, 41)  # tpyc: settled(41: int8)
    d: Any = cast(int64, cast(int8, 43))  # tpyc: settled(43: int64)
    show(44)  # tpyc: settled(44: int)
    xs: list[Any] = [45, cast(int64, 48), 1.5]  # tpyc: settled(45: int) settled(48: int64) settled(1.5: float)
    xs.append(49)  # tpyc: settled(49: int)
    ds: dict[int8, Any] = {1: 50}  # tpyc: settled(1: int8) settled(50: int)
    ds[2] = 51  # tpyc: settled(2: int8) settled(51: int)
    t: tuple[Any, int8] = (52, 53)  # tpyc: settled(52: int) settled(53: int8)
    # a select is boxed at its arms' type, a boxed container at its own
    s: Any = 54 if c else 55  # tpyc: settled(54: int32) settled(55: int32)
    e: Any = [56]  # tpyc: settled(56: int32)
    p: Any = (57, 58)  # tpyc: settled(57: int32) settled(58: int32)
    print("c_box", a, b, d, xs, ds, t[1], s, e, p, boxed_result())


def main() -> None:
    slots(6, 7)
    boxes(True)
