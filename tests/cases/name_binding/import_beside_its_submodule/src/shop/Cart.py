from typing import Final
from tpy import Own


class Cart:
    STEP: Final = 10
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    @staticmethod
    def of(n: int) -> 'Own[Cart]':
        return Cart(n)
