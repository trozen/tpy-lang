from typing import Final
from tpy import int32


class TimeoutError:
    def __init__(self, v: int32) -> None:
        self.v = v


LIMIT: Final = 5
count = 3
