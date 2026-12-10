# A `@native` class emits no struct, so a class macro's constructor out of
# its field order decides no member order.
from tpy import int32
from tpy.extern import native
from ctormac import add_init


def mark(tag: str, n: int32) -> int32:
    print(tag, "mark", n)
    return n


@add_init
@native("NativePair")
class NativePair:  # tpyc: ok
    a: int32
    b: int32


def main() -> None:
    print("native ok")
