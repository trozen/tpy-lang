# `__del__` of a binding always means the C++ destructor: no other function can be
# named for it.

from tpy.extern import native


@native("std::string")
class NativeStr:
    def __init__(self) -> None: ...

    # `clear` would never run when the object ends.
    @native("clear")
    def __del__(self) -> None: ...  # tpyc: error(/'__del__' is the destructor and cannot be bound to another function/)


def main() -> None:
    s = NativeStr()


main()
