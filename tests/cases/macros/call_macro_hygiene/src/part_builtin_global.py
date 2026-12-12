# A builtin a macro calls is the builtin even where the caller's module
# defines a function of that name.
from hm import count_len


def len(xs: list[int]) -> int:
    return 99


def main() -> None:
    xs = [1, 2, 3]
    # the builtin `len`, not the module's
    print("builtin under global", count_len(xs), len(xs))  # tpyc: ok
