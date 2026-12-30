# The rows of a named list of lists are built already, those of one written in the call
# convert (docs/LANGUAGE_FEATURES.md "Implicit widening").
from tpy import int32, int64


def count(v: list[list[int64 | None]]) -> None:
    print(len(v))


def f(p: int32 | None) -> None:
    count([[p]])
    xss = [[p]]
    count(xss)  # tpyc: error(/Type mismatch in argument 'v': expected list\[int64 \| None\], got list\[int32 \| None\]/)


def main() -> None:
    f(7)


main()
