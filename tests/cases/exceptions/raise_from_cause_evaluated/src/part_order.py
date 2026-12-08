# Which object exists before the cause runs: a fresh one is built first and
# held across it; a value operand is read; a class cause that only names
# storage runs nothing.
from tpy import Own
from fixtures import Loud, Quiet, ModErr, note


def virtual_raise() -> None:
    # OSError dispatches its raise (errno 2 -> FileNotFoundError); the
    # object is still built before the cause.
    raise OSError(2, note("os operand")) from Loud(note("os cause"))  # tpyc: warning(/the cause is evaluated but not attached/)


def value_operand() -> None:
    # A bound exception is raised as it stands after the cause.
    e = Loud("bound")
    raise e from Loud(note("value cause"))  # tpyc: warning(/the cause is evaluated but not attached/)


def both_classes() -> None:
    # CPython instantiates the raised class, then the cause class.
    raise Quiet from ModErr  # tpyc: warning(/the cause is evaluated but not attached/)


def generic_classes[T](x: T, k: int) -> None:
    # A generic body is analyzed again per instantiation: both class
    # spellings keep their order there, as in the concrete twins above.
    if k == 0:
        raise Quiet from Loud(note("generic cause"))  # tpyc: warning(/the cause is evaluated but not attached/)
    raise Quiet from ModErr  # tpyc: warning(/the cause is evaluated but not attached/)


def make_err(tag: str) -> Own[Loud]:
    print("  make_err runs")
    return Loud(tag)


def call_result() -> None:
    # A raised call result is computed before the cause.
    raise make_err("made") from Loud(note("call cause"))  # tpyc: warning(/the cause is evaluated but not attached/)


class Keeper:
    err: Loud

    def __init__(self) -> None:
        self.err = Loud("kept")


def field_cause(k: Keeper) -> None:
    # A field chain only reads: nothing is emitted for it.
    raise Loud("field") from k.err  # tpyc: warning(/the cause is evaluated but not attached/)


def main() -> None:
    try:
        virtual_raise()
    except FileNotFoundError as e:
        print("virtual: caught FileNotFoundError", e.errno)
    try:
        value_operand()
    except Loud as e:
        print("value operand: caught", e.tag)
    try:
        both_classes()
    except Quiet:
        print("both classes: caught Quiet")
    try:
        call_result()
    except Loud as e:
        print("call result: caught", e.tag)
    k = Keeper()
    try:
        field_cause(k)
    except Loud as e:
        print("field cause: caught", e.tag)
    for n in range(2):
        try:
            generic_classes("t", n)
        except Quiet:
            print("generic classes: caught Quiet", n)
