# `in d.values()` compares numbers of different types, but still refuses a
# needle no value can equal (BUGS.md#membership-needle-type-mismatch-rejects).
from tpy import int32, int64


def f(d: dict[str, int32], n: int64, s: str) -> None:
    print(n in d.values())
    print(s in d.values())  # tpyc: error(/membership test.*expected int32, got str/)


def main() -> None:
    f({"a": 1}, 1, "a")


main()
