# A `@native` getter's view result points into its receiver: returned from a
# local receiver it would dangle, so it is refused.
from tpy import StrView
from tpy.extern import native


@native("CppThing")
class Thing:
    def __init__(self) -> None: ...
    @property
    def name(self) -> StrView: ...


def f() -> StrView:
    t = Thing()
    return t.name  # tpyc: error(/Cannot return StrView referencing a local or temporary/)


def main() -> None:
    print(f())


main()
