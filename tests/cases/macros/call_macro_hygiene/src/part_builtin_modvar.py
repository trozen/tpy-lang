# A builtin a macro calls is the builtin where the caller's module binds
# that name to a variable.
from hm import count_len

len = 5


def main() -> None:
    xs = [1, 2, 3]
    # the builtin `len`, not the module's variable
    print("builtin under module variable", count_len(xs), len)  # tpyc: ok
