# An unpack head storing into a local a sibling arm declares `int8` stores
# each element of the container, an int32 that may not fit, so it is
# refused as the scalar head's twin is (the store spells no range check).
from tpy import int8


def f(c: bool) -> None:
    if c:
        for a, b in [(1, 2), (300, 4)]:  # tpyc: error(/for-loop rebinds existing variable 'a' of type 'int8' with elements of type 'int32'/)
            print(a, b)
    else:
        a: int8 = 1
    print(a)


f(True)
