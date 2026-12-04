# A subscripted dotted annotation naming a module's function binding is no
# generic type, even one spelled like a builtin, as its bare-import twin.
from tpy import int32
import bridge


def f(x: bridge.list[int32]) -> int32:  # tpyc: error(/Unknown type: bridge.list/)
    return x[0]


print(f([5]))
