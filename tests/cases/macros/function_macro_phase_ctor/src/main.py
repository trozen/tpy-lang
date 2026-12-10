# A constructor's C++ member order follows the constructor as the macros
# left it: a function macro, a class macro or a builder may reorder the
# field initializations, and the members are laid out (and initialized)
# in that order, as the hand-written expansion would be.
import builtins
from tpy import int32, ReturnException
from ctormac import add_init, drop_first, swap, swap_targets
import part_layout
import part_builder
import part_native


def mark(tag: str, n: int32) -> int32:
    print(tag, "mark", n)
    return n


def text(tag: str) -> str:
    print(tag, "text")
    return "failed"


class Reversed:
    a: int32
    b: int32

    # Statement reversal: `b` is initialized first, as written by the macro.
    @swap
    def __init__(self) -> None:  # tpyc: ok
        self.a = mark("reversed", 1)
        self.b = mark("reversed", 2)


class InPlace:
    a: int32
    b: int32

    # In-place edit: the same statements, their targets exchanged.
    @swap_targets
    def __init__(self) -> None:
        self.a = mark("inplace", 1)
        self.b = mark("inplace", 2)


@add_init
class MadeByClassMacro:
    a: int32
    b: int32


class Failed(Exception, ReturnException):
    message: str
    code: int32

    # A return exception's own `message` initialized by the parent call:
    # the macro drops the first statement, so `message` comes first.
    @drop_first
    def __init__(self, code: int32) -> None:
        self.message = "first"
        super().__init__(text("failed"))
        self.code = mark("failed", code)


class Coded(Exception, ReturnException):
    message: str
    code: int32

    # No macro: the parent initializer sets `message` before `code`.
    def __init__(self, code: int32) -> None:
        super().__init__(text("coded"))
        self.code = mark("coded", code)


class Qualified(Exception, ReturnException):
    message: str
    code: int32

    # The parent initializer spelled through its module is the same call.
    @drop_first
    def __init__(self, code: int32) -> None:
        self.message = "first"
        builtins.Exception.__init__(self, text("qualified"))
        self.code = mark("qualified", code)


def main() -> None:
    r = Reversed()
    print("reversed", r.a, r.b)
    p = InPlace()
    print("inplace", p.a, p.b)
    c = MadeByClassMacro()
    print("class_macro", c.a, c.b)
    f = Failed(7)
    print("failed", f.message, f.code)
    e = Coded(8)
    print("coded", e.message, e.code)
    q = Qualified(9)
    print("qualified", q.message, q.code)
    part_layout.main()
    part_builder.main()
    part_native.main()


main()
