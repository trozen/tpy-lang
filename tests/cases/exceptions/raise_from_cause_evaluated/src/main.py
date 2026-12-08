# `raise X from <cause>` evaluates the cause after the raised object, as
# CPython does, then raises X (TPy records no chain: warned).
from tpy import int32
from fixtures import Loud, Quiet, note, boom, bump
import fixtures
import part_positions
import part_order


class NoInit(Exception):
    pass


class Outer:
    class Inner(Exception):
        def __init__(self) -> None:
            super().__init__("inner")
            print("  Inner built")


def both(left: bool, right: bool) -> None:
    # The raised object is built first; a raising operand skips the cause.
    if left:
        raise Loud(boom("operand")) from Loud(note("cause"))  # tpyc: warning(/the cause is evaluated but not attached/)
    if right:
        raise Loud(note("operand")) from Loud(boom("cause"))  # tpyc: warning(/the cause is evaluated but not attached/)
    raise Loud(note("operand")) from Loud(note("cause"))  # tpyc: warning(/the cause is evaluated but not attached/)


def type_form() -> None:
    # A class raised by name is instantiated at the raise, after the cause.
    raise Quiet from Loud(note("cause"))  # tpyc: warning(/the cause is evaluated but not attached/)


def class_causes(k: int32) -> None:
    # A class cause is instantiated, after the raised object.
    if k == 0:
        raise Loud("raised") from fixtures.ModErr  # tpyc: warning(/the cause is evaluated but not attached/)
    if k == 1:
        raise Loud("raised") from Outer.Inner  # tpyc: warning(/the cause is evaluated but not attached/)
    raise Loud("raised") from NoInit  # tpyc: warning(/the cause is evaluated but not attached/)


def name_cause() -> None:
    # A cause that only reads runs nothing.
    try:
        raise KeyError("inner")
    except KeyError as inner:
        raise ValueError("outer") from inner  # tpyc: warning(/the cause is evaluated but not attached/)


def walrus_cause(box: list[int32]) -> None:
    # A walrus in the cause binds before the raise.
    n = 0
    try:
        raise ValueError("w") from RuntimeError(str(n := bump(box)))  # tpyc: warning(/the cause is evaluated but not attached/)
    except ValueError:
        print("walrus bound", n)


def mutating_cause(xs: list[int32]) -> None:
    # The operand reads xs before the cause pops it.
    raise ValueError(str(len(xs))) from RuntimeError(str(xs.pop()))  # tpyc: warning(/the cause is evaluated but not attached/)


def run(tag: str, left: bool, right: bool) -> None:
    try:
        both(left, right)
    except Loud as e:
        print(tag, "caught", e.tag)
    except KeyError:
        print(tag, "caught KeyError")


def main() -> None:
    run("both run:", False, False)
    run("operand raises:", True, False)
    run("cause raises:", False, True)
    try:
        type_form()
    except Quiet:
        print("type form: caught Quiet")
    for k in range(3):
        try:
            class_causes(k)
        except Loud as e:
            print("class cause: caught", e.tag)
    try:
        name_cause()
    except ValueError as e:
        print("name cause: caught", e)
    try:
        raise ValueError("none") from None  # tpyc: warning(/context suppression/)
    except ValueError as e:
        print("from None: caught", e)
    box = [0]
    walrus_cause(box)
    print("walrus box", box)
    xs = [1, 2]
    try:
        mutating_cause(xs)
    except ValueError as e:
        print("mutating cause: caught", e, "left", xs)
    part_positions.main()
    part_order.main()


main()
