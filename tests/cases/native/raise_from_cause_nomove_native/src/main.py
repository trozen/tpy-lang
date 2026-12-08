# A `@nomove` native exception raised with a cause that runs code: held across
# the cause and thrown by copy, since its move constructor is deleted.
from tpy import nomove
from tpy.extern import native


@nomove
@native("::PinnedErr")
class PinnedErr(Exception):
    def __init__(self) -> None: ...


def note(tag: str) -> None:
    print("note", tag)


def f() -> None:
    raise PinnedErr() from note("cause")  # tpyc: warning(/the cause is evaluated but not attached/)


def main() -> None:
    try:
        f()
    except PinnedErr:
        print("caught")


main()
