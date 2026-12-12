# A failing macro expansion is reported only if analysis reaches its call: in
# an arm sema decides dead (a False local, a narrowed isinstance) it is not.
# A helper an expansion in such an arm emits is not compiled.
import struct

from tpy import int32
from outmac import MakeGenerated


def calcsize_dead() -> None:
    mode = False
    answer = 4
    if mode:
        # the format error is held, never reported
        answer = struct.calcsize("Z")  # tpyc: ok
    print("calcsize", answer)


def narrowed_dead(n: int32) -> None:
    if isinstance(n, str):
        print(struct.calcsize("Z"))  # tpyc: ok
    print("narrowed", n)


def builder_dead() -> None:
    mode = False
    if mode:
        # an unsupported builder position, held as well
        print(MakeGenerated())  # tpyc: ok
    print("builder", 4)


def helper_dead(data: bytes) -> None:
    mode = False
    if mode:
        # its unpack helper is not compiled
        print(struct.unpack("<hhh", data))  # tpyc: ok
    print("helper dead", struct.unpack("<h", data))


def main() -> None:
    calcsize_dead()
    narrowed_dead(3)
    builder_dead()
    helper_dead(b"\x05\x00")


main()
