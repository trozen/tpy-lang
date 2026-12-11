# The value type the defaults of `part_header` build.
from tpy import ValueType, int64


class Dur(ValueType):
    ms: int64

    def __init__(self, s: int64) -> None:
        self.ms = s * 1000
