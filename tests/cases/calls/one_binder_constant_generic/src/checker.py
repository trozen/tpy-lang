# A generic class defined outside the module whose protocols name it.
from tpy import int32


class Checker[K]:
    def use(self, x: K) -> int32:
        return 1
