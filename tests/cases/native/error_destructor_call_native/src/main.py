# Tests error: __del__ of a @native class called by hand, refused as on any
# other class.

from tpy.extern import native


@native("std::string")
class NativeStr:
    def __init__(self) -> None: ...
    def __del__(self) -> None: ...


def main() -> None:
    s = NativeStr()
    s.__del__()  # tpyc: error(/'__del__' cannot be called directly/)


main()
