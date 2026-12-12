# struct.unpack / unpack_from expand to one emitted helper per (operation,
# offset mode, format): the data and a runtime offset are evaluated once, as
# the arguments of a call; a literal offset folds into the reads.
import struct

from tpy import int32

calls = 0


def off() -> int32:
    global calls
    calls += 1
    return 2


def main() -> None:
    data = b"\x01\x00\x02\x00\x03\x00"
    # runtime offset: `off()` runs once
    a, b = struct.unpack_from("<hh", data, off())  # tpyc: ok
    print("runtime offset", a, b, calls)
    # literal offset: folded, no added check
    c, d = struct.unpack_from("<hh", data, 0)  # tpyc: ok
    print("literal offset", c, d)
    # no offset, same format: its own helper
    e, f, g = struct.unpack("<hhh", data)  # tpyc: ok
    print("no offset", e, f, g)
    # CPython's keyword: the offset by name
    h, i = struct.unpack_from("<hh", data, offset=2)  # tpyc: ok
    print("keyword offset", h, i)
    # one parsed layout, two spellings: one helper
    print("same layout", struct.unpack("<BB", b"\x01\x02"), struct.unpack("<2B", b"\x03\x04"))  # tpyc: ok


main()
