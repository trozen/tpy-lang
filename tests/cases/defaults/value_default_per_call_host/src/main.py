# A per-call default is no C++ default argument: hand-written C++ including
# the generated header passes it (`wait(Dur(20))`), and calls `scaled()`
# with no argument for its constant default.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import ValueType, int64
from tpy.extern import native


class Dur(ValueType):
    ms: int64

    def __init__(self, s: int64) -> None:
        self.ms = s * 1000


def wait(d: Dur = Dur(20)) -> int64:  # tpyc: ok
    return d.ms


def scaled(k: int64 = 3) -> int64:  # tpyc: ok
    return k * 1000


# defined in native_types.cpp: `::tpyapp::main::wait(Dur(20))` plus
# `::tpyapp::main::scaled()`
@native("host_wait")
def host_wait() -> int64: ...


def main() -> None:
    print(wait(), host_wait())


main()
