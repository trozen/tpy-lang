# A bodiless @readonly @native binding's C++ signature is its author's
# (`poke(Box&)`), so a readonly argument there is still refused
# (BUGS.md#readonly-arg-at-whole-readonly-callee-refused).
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import readonly, int32
from tpy.extern import native


@native("nat::Box")
class Box:
    v: int32


@readonly
@native("nat::poke")
def poke(b: Box) -> int32: ...


@readonly
def run(b: Box) -> int32:
    return poke(b)  # tpyc: error(/Cannot pass readonly\[Box\] as mutable Box in argument 'b'/)


def main() -> None:
    b = Box(1)
    print(run(b), b.v)


main()
