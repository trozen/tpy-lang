# What the macros' expansions reach through macro_deps.
from tpy import ValueType, int32


class Gap(ValueType):
    def __init__(self, ms: int32) -> None:
        self.ms = ms


class Wait:
    # a per-call default, filled where a call omits it
    def __init__(self, n: int32, g: Gap = Gap(40)) -> None:
        self.n = n
        self.g = g
