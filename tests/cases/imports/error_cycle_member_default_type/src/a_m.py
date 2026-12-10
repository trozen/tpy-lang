# Cycle member whose default reads a later peer's enum member at an int32 slot.
from tpy import int32
import z_m


def use(k: int32 = z_m.ZE.Y) -> int32:  # tpyc: error(/Default 'z_m.ZE.Y' has enum type 'z_m.ZE', which does not match the declared parameter type 'int32'/)
    return k
