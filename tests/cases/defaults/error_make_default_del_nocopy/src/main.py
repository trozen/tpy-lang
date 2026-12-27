# `make_default` refuses a class declared `@nocopy` with its own `__del__`,
# whatever its `__init__`. CPython builds it, and `Outer()` compiles here too:
# BUGS.md#make-default-refuses-own-zero-arg-init.
from tpy import make_default, nocopy


@nocopy
class Outer:
    def __init__(self) -> None:
        print("open")

    def __del__(self) -> None:
        print("close")


def main() -> None:
    o = make_default[Outer]()  # tpyc: error(/Type 'Outer' does not satisfy 'Default'/)
    print("end")


main()
