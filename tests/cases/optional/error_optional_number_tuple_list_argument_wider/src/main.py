# As error_optional_number_list_argument_wider, for a list whose tuples hold the
# Optional beside a plain number: the named list is built, a written one converts.
from tpy import int32, int64


def count(v: list[tuple[int64 | None, int32]]) -> None:
    print(len(v))


def f(p: int32 | None) -> None:
    count([(p, 1)])
    xs = [(p, 1)]
    count(xs)  # tpyc: error(/Type mismatch in argument 'v': expected tuple\[int64 \| None, int32\], got tuple\[int32 \| None, int32\]/)


def main() -> None:
    f(7)


main()
