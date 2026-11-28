# A base method that writes nothing but opts out of readonly.
from tpy import readonly


class Base:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    @readonly(False)
    def get(self) -> int:
        return self.x
