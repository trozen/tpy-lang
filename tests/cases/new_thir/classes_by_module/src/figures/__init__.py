# A package with a class of its own.
from tpy import *


class Frame:
    size: int32

    def __init__(self, size: int32) -> None:
        self.size = size
