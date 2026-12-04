# Defines the class the bridge imports and then shadows.
from tpy import int32


class Original:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x
