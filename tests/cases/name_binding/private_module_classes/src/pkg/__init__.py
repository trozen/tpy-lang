from ._a import Rec as Renamed, X as A
from ._b import X as B


# A class beside the same-named ones of the package's private modules.
class X:
    log: list[str]

    def __init__(self) -> None:
        self.log = ["pkg"]

    def tag(self) -> str:
        return "pkg"
