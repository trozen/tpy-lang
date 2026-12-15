# Keyword arguments built into an imported `**kw: Unpack[Opts]` TypedDict
# while this module declares a `@native` class of the same name.
from tpy.extern import native
from kwargs_api import get


@native("int")
class Opts:
    pass


def main() -> None:
    # The call constructs `kwargs_api.Opts`, not this module's native class.
    print("native kwargs", get(dose=8))  # tpyc: ok
