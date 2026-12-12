# A readonly argument lands at a `@readonly` binding's parameter as at a
# `@readonly` TPy function's: the declaration is the ABI contract, so the
# binding's C++ takes the parameter const (`poke(const Box&)`); the same for
# a `@cpp_template` binding and for a readonly name narrowed by isinstance().
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import readonly, int32
from tpy.extern import native, cpp_template


@native("nat::Box")
class Box:
    v: int32


@readonly
@native("nat::poke")
def poke(b: Box) -> int32: ...


@readonly
@cpp_template("({0}.v * 10)")
def tenfold(b: Box) -> int32: ...


@readonly
def run(b: Box) -> int32:
    return poke(b)  # tpyc: ok


# A narrowed readonly name meets the binding's parameter as the
# un-narrowed name does.
@readonly
def run_narrowed(x: Box | int32) -> int32:
    if isinstance(x, Box):
        return poke(x)  # tpyc: ok
    return x


@readonly
def run_template(b: Box) -> int32:
    return tenfold(b)  # tpyc: ok


def main() -> None:
    b = Box(1)
    u: Box | int32 = b
    print(run(b), b.v)
    print("narrowed", run_narrowed(u))
    print("template", run_template(b))
    b.v = 7
    print(run(b), b.v)
    print("narrowed", run_narrowed(u))
    print("template", run_template(b))


main()
