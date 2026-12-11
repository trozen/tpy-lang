# Declares the alias the relay imports.
from tpy import int32


class Circle:
    def __init__(self, r: int32) -> None:
        self.r = r


type Shape = Circle | int32
