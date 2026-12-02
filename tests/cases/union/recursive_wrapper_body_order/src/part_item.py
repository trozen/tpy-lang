# A class part_aliases imports under another name, beside a local alias
# named like it.
from tpy import int32


class Item:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

