# The value types the placeholder sections declare ahead of their values.
from tpy import ValueType, int32


class Noisy(ValueType):
    v: int32

    def __init__(self, v: int32 = 0) -> None:
        print("noisy init", v)
        self.v = v


class Quiet(ValueType):
    v: int32

    def __init__(self, v: int32 = -1) -> None:
        self.v = v
