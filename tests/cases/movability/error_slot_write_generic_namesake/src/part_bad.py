# The @nomove namesake.
from tpy import int32, nomove


@nomove
class P:
    def __init__(self, x: int32) -> None:
        self.x = x
