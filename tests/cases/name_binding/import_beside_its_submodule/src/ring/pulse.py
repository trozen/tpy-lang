import ring
from tpy import int32
from tpy.extern import export


@export("pulse", binding="C")
def beat(n: int32) -> int32:
    return n * 2


def back() -> int:
    return ring.base()
