# Defines the class the bridge's star import binds and then shadows.
from tpy import int32


class Renamed:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x
