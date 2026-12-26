# The name is bound below the class by an import, and by a star.
class Cup:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    @property
    def twice(self) -> int:
        return self.n * 2

    @staticmethod
    def nine() -> int:
        return 9


from shapes import property
from shapes import *


def main() -> None:
    print("import:", Cup(2).twice, property(3), Cup.nine(), staticmethod(3))
