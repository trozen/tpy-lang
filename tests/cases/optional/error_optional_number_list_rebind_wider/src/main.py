# A list built of `int32 | None` cannot be rebound to one of `int64 | None`: the
# rebind names both list types (the wider twin of error_optional_number_list_rebind).
from tpy import int32, int64


def f(x: int32 | None, y: int64 | None) -> None:
    items = [x]
    print(len(items))
    items = [y]  # tpyc: error(/reassignment to 'items': expected list\[int32 \| None\], got list\[int64 \| None\]/)
    print(len(items))


def main() -> None:
    f(None, 5000000000)


main()
