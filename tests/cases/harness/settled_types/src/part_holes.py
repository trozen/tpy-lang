# Settled types where one literal meets one slot in an unusual shape: unary
# over a select, equal or dead arms, union needles, an Optional comparison.
from tpy import int8, int64, float32, Array


def unary_and_arms(c: bool) -> None:
    # a unary operator's operand enters the method as its receiver
    print("h_unary", -(2 if c else 2), ~(3 if c else 3), -(4.5 if c else 4.5))  # tpyc: settled(2: int32) settled(3: int32) settled(4.5: float)
    # the nearest shape: a unary operator over a token folds
    print("h_fold", -6)
    # equal tuple arms keep their own types, element by element
    p = (1, 5) if c else (1, 5)  # tpyc: settled(1: int32) settled(5: int32)
    print("h_arms", p)
    # only the live arm of a constant condition enters the slot, once
    q: tuple[int64, int8] = (8, 9) if True else (10, 11)  # tpyc: settled(8: int64) settled(9: int8)
    print("h_const_cond", q)


def needles(arr: Array[int8 | int64, 2], xs: list[int8 | int64], o: int8 | None,
            f: float, fs: list[float32]) -> None:
    # the needle in a container of union elements: the member the check lands
    print("h_in_union", 17 in arr, 19 in xs)  # tpyc: settled(17: int64) settled(19: int64)
    # through an Optional: the payload's method, either side
    print("h_opt", o == 5, 7 == o)  # tpyc: settled(5: int8) settled(7: int8)
    # a list's `__contains__` takes any needle: its own type
    print("h_f32_in", 1.5 in fs)  # tpyc: settled(1.5: float)
    print("h_f64", f == 9007199254740992)  # tpyc: settled(9007199254740992: float)


def main() -> None:
    unary_and_arms(True)
    arr: Array[int8 | int64, 2] = [17, 2]  # tpyc: settled(17: int64) settled(2: int64)
    needles(arr, [19], 5, 2.5, [1.5])
