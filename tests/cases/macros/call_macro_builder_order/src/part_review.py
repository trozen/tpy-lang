# Builders whose emitted bodies a call-macro pass reads: a quoted tuple swap
# keeps the builder's own local names, and a re-exported builder's output
# reaches its defining module's macro_deps; a builder temporary takes no
# helper's spelling.
from tpy import int32
from outmac import MakeSwap, MakeTmpFn, read_value
from sizebridge import SizeOf


def swap() -> int32:
    b = MakeSwap()
    # `a, b = b, a` in the builder's quoted body
    result = b.end()  # tpyc: ok
    return result


def size_through_bridge() -> int32:
    b = SizeOf()
    # imported through a module that re-exports the builder
    result = b.end()  # tpyc: ok
    return result


def tmp_fn() -> int32:
    b = MakeTmpFn()
    # a builder temporary and a call macro's helper are both generated
    # names: neither takes the other's spelling
    result = b.end()  # tpyc: ok
    return result


def main() -> None:
    print("builder tuple swap", swap())
    print("builder re-exported", size_through_bridge())
    print("builder temporary beside a helper", read_value(), tmp_fn())  # tpyc: ok
