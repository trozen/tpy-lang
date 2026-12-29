# A package re-exporting a function under its submodule's name leaves the
# submodule's C++ namespace alone: `native_types.hpp` spells it.
from binding import widen
from pkg.area import Shape, area


def main() -> None:
    s = Shape(3)
    widen(s)  # C++ takes `tpyapp::pkg::area::Shape&`
    print(area(s))


main()
