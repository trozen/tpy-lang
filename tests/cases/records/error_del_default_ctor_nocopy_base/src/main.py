# A class with its own `__del__` and a base declared `@nocopy` gets no
# compiler-made constructor: `@nocopy` holds for the subclass (the text:
# BUGS.md#del-default-ctor-nocopy-text).
from tpy import int32, nocopy


@nocopy
class Base:
    xs: list[int32]


class Outer(Base):
    def __del__(self) -> None:
        print("outer")


def main() -> None:
    o = Outer()  # tpyc: error(/'Outer\(\)' cannot be constructed without arguments/)
    print("end")


main()
