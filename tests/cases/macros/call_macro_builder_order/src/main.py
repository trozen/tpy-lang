# Call macros expand in the batch order of the eager phase: a function
# macro sees a function a builder in an EARLIER definition emitted only once
# that definition's builder ran (`second()` sees none yet); a call macro in a
# builder's literal slot expands before the builder reads the slot. A call
# macro is reached through a macro module's macro_deps alone.
import argparse
import struct

from tpy import int32
from outmac import MakeGenerated, MakeNamed, MakeWork, saw_generated
from pm import m_id
import part_deps
import part_indexed
import part_review


def first() -> int32:
    b = MakeGenerated()
    result = b.build()
    return result


# the function macros of one batch run before any builder of it
@saw_generated  # tpyc: ok
def second() -> int32:
    return 0


def literal_slot() -> None:
    parser = argparse.ArgumentParser(prog="p")
    # the builder reads the expanded literal
    parser.add_argument("--host", default=m_id("localhost"))  # tpyc: ok
    args = parser.parse_args([])
    print("literal slot", args.host)
    # a call macro's helper names installed before the builder declares its
    # own in the same module
    v = struct.unpack("<i", b"*\x00\x00\x00")  # tpyc: ok
    print("struct before builder", v)


def fresh_param() -> int32:
    b = MakeWork()
    # an emitted function's parameter is a generated name
    x = b.end(9)  # tpyc: ok
    return x


def named_decls() -> int32:
    b = MakeNamed()
    # a generated record field and function name
    result = b.end()  # tpyc: ok
    return result


def main() -> None:
    print("batch", first(), second())
    part_deps.main()
    part_indexed.main()
    part_review.main()
    literal_slot()
    print("builder fresh param", fresh_param())
    print("builder named declarations", named_decls())


main()
