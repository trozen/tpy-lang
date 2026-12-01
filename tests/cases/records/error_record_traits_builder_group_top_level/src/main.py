# A builder expansion written as a module-level statement whose emitted
# record breaks a bound it spells is refused, as inside a function: the bound
# check waits for the group's solve and reads the group's names.
from tpy import Own, Ptr, Send, int32

from _bound_builder import BoundConfig


class Parcel[T: Send]:
    def __init__(self, v: T) -> None:
        self.v = v


class Recipe:
    @staticmethod
    def get() -> Own[Parcel[int32]]:
        return Parcel(34)


class Raw:
    p: Ptr[int32]


bound = BoundConfig()
bound.add("host", "localhost")
cfg = bound.build()  # tpyc: error(/Type argument 'list\[\w+\]' does not satisfy bound 'Send' for type parameter 'T' of 'Parcel'/)
print("top-level bound:", cfg.host)
