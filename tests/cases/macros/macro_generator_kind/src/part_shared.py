# One def object a class macro installs on two classes: each class
# analyzes its own copy; beside them the hand-written twins. So do a
# deferred class macro, a builder's records and a builder's functions.
from tpy import int32
from genmac import MakeShared, add_pair_sum, add_shared, add_shared_late


@add_shared
class IntBox:  # tpyc: ok
    v: int32

    def __init__(self) -> None:
        self.v = 7


@add_shared
class StrBox:  # tpyc: ok
    v: str

    def __init__(self) -> None:
        self.v = "s"


class IntBoxTwin:
    v: int32

    def __init__(self) -> None:
        self.v = 7

    def holds_i32(self) -> bool:
        return isinstance(self.v, int32)


class StrBoxTwin:
    v: str

    def __init__(self) -> None:
        self.v = "s"

    def holds_i32(self) -> bool:
        return isinstance(self.v, int32)


# Deferred class macro: the same def, installed after the eager macros.
@add_shared_late
class IntLate:  # tpyc: ok
    v: int32

    def __init__(self) -> None:
        self.v = 7


@add_shared_late
class StrLate:  # tpyc: ok
    v: str

    def __init__(self) -> None:
        self.v = "s"


def check_int_twin(x: int32) -> bool:
    def inner() -> bool:
        return isinstance(x, int32)
    return inner()


def check_str_twin(x: str) -> bool:
    def inner() -> bool:
        return isinstance(x, int32)
    return inner()


# A cached quoted method also installed in `part_reuse`.
@add_pair_sum
class Pairs:  # tpyc: ok
    def __init__(self) -> None:
        pass


def main() -> None:
    # The subject: `self.v` is each class's own field.
    print("shared_macro_def", IntBox().holds_i32(), StrBox().holds_i32())
    print("shared_twin_def", IntBoxTwin().holds_i32(), StrBoxTwin().holds_i32())
    print("shared_deferred_def", IntLate().holds_i32(), StrLate().holds_i32())
    # Builder records: the same def as each record's method.
    mi = MakeShared()
    ri = mi.int_box(7)
    ms = MakeShared()
    rs = ms.str_box("s")
    print("shared_builder_record", ri.holds_i32(), rs.holds_i32())
    # Builder functions: the same nested def in each function's body.
    ci = MakeShared()
    hi = ci.check_int(1)
    cs = MakeShared()
    hs = cs.check_str("s")
    print("shared_builder_nested", hi, hs)
    print("shared_twin_nested", check_int_twin(1), check_str_twin("s"))
    print("shared_cached_quote", Pairs().pair_sum([(2, 3)]))
