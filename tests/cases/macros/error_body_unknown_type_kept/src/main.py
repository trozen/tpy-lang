# A local annotation is checked on the body as the function macro left it: a kept line
# naming an unknown type is refused at its line.
from tpy import int32
from keepmac import keep_first


@keep_first
def f() -> int32:
    x: Unavailable = 1  # tpyc: error(/Unknown type: Unavailable/)
    return 1


print(f())
