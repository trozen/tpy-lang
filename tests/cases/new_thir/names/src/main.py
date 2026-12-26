# Names that mean something else in C++, in each place a name can have; and a variable
# of the module that has the name of what the generated code adds, or of a local.
from tpy import *

initialized = 7
errno = 1
int32_t = 2
_h0 = 40
__s0 = 50
hidden = 60
_CACHE = 70
py_CACHE = 71
_SIZE_T = 72
EOF_ = 73
MOD_A = 74


def NULL(EOF: int32) -> int32:
    stdin = EOF + 1
    return stdin


def SYS_read(uint8_t: int32, new: int32 = 3) -> int32:
    global errno
    errno = errno + uint8_t
    return errno * new


def three(a: int32, b: int32, c: int32) -> int32:
    return a * 100 + b * 10 + c


def __tpy_init(n: int32) -> int32:
    return n * 2


def __LINE__(_SIZE_T: int32, __FILE__: int32) -> int32:
    global _CACHE
    _CACHE += 1
    __COUNTER__ = _SIZE_T + _CACHE
    new = __COUNTER__ * 2
    new_ = new + py_CACHE
    return new_ + __FILE__ - new


def shadows(hidden: int32) -> int32:
    initialized = hidden * 2
    return initialized


def shown() -> int32:
    return hidden


def kept() -> None:
    # The middle of the chain is kept in a `_h0` of the function, beside the module's.
    print(1 < SYS_read(0) < _h0)
    print(three(c=SYS_read(1), a=_h0, b=SYS_read(2)))
    print(SYS_read(1) + __s0 + SYS_read(1))


print(initialized)
print(NULL(3))
print(SYS_read(4))
print(int32_t)
print(__tpy_init(4))
print(__LINE__(1, 2) + _SIZE_T + EOF_ + MOD_A)
print(-2147483647 - 1)
print(shadows(1) + shown())
kept()
print(errno)
