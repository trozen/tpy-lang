# A module in a package.
from __future__ import annotations
from tpy import *


class Line:
    length: int32

    def __init__(self, length: int32) -> None:
        self.length = length

    def longer(self, by: int32) -> Own[Line]:
        return Line(self.length + by)
