# A list written for the rebind would convert, but is refused with both list types;
# plain numbers rebind (BUGS.md#optional-number-list-rebind-refused).
from tpy import int32


def f(p: int32 | None, q: int | None, c: bool) -> None:
    xs = [q]
    if c:
        xs = [p]  # tpyc: error(/reassignment to 'xs': expected list\[int \| None\], got list\[int32 \| None\]/)
    print(len(xs))


def main() -> None:
    f(1, 2, True)


main()
