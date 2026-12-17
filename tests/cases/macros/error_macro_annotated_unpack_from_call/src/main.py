# A tuple target a macro typed keeps its type when a later macro replaces the
# literal by a call, as `x: str` written before `x, y = pair()` does.
from tpy import int32
from tuplemac import annotate_first, unpack_from_call


def pair() -> tuple[int32, int32]:
    return 3, 4


@unpack_from_call(callee="pair")
@annotate_first
def f() -> str:
    x, y = 1, 2  # tpyc: error(/Type mismatch in tuple unpacking: expected str, got int32/)
    return x


def main() -> None:
    print(f())


main()
