# Error: a @native stub declaring __del__ and no __copy__ declares a
# non-copyable type, as the user class with the same declaration does, so
# `copy()` of it is refused at the call.
from tpy import copy, int32
from tpy.extern import native


@native("std::string")
class NativeStr:
    def __init__(self) -> None: ...

    def __del__(self) -> None: ...

    @native("append")
    def append(self, s: str) -> None: ...

    @native("size")
    def size(self) -> int32: ...


def main() -> None:
    a = NativeStr()
    a.append("ab")
    b = copy(a)  # tpyc: error(/Cannot copy 'NativeStr': it defines __del__ and no __copy__ of its own/)
    b.append("c")
    print("native:", a.size(), b.size())


main()
