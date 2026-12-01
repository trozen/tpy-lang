# A bare free `@native` binding: its C++ symbol is its own name. Also the
# types `part_members` asks of a binding after this module's facts are
# final: a member `@readonly` by inference, a record sharing a short name.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import ValueType, int32
from tpy.extern import cpp_template, native


@native
def twice(n: int32) -> int32: ...


class Gauge:
    # No field: what a binding may write of a `Gauge` is its members'.
    def read(self) -> int32:
        return 4


@cpp_template("{0}.read()")
def read_gauge(g: Gauge) -> int32: ...


def warm(g: Gauge) -> int32:
    # `read_gauge(g: Gauge)` may write `g` by its signature: `g` stays mutable
    return read_gauge(g)


class W(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n
