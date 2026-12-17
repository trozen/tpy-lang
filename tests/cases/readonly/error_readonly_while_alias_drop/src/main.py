# readonly[T]: a local declared mutable bound from a readonly param is refused
# at the binding, before the loop that rebinds it (LANGUAGE_FEATURES
# "Readonly locals").
from tpy import int32, readonly

class Box:
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
    def set_v(self, v: int32) -> None:
        self.v = v

def observe(p: readonly[Box], flag: bool, q: Box) -> None:
    alias: Box = p  # tpyc: error(/Cannot pass readonly\[Box\] as mutable Box in variable 'alias'/)
    while flag:
        alias = q
    alias.set_v(int32(99))
