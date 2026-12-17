# A subscripted builder name is an ordinary call, not a builder start (the
# trace would drop the index expression): calling the builder class is refused.
from tpy import int32
from bmac import Make


def select() -> int32:
    return 0


def work() -> int32:
    m = Make[select()]()  # tpyc: error(/Unknown function 'Make' in module 'bmac'/)
    v = m.build()
    return v


print(work())
