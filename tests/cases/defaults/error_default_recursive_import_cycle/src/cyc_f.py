from tpy import ValueType, int64
import cyc_g


class F(ValueType):
    n: int64

    def __init__(self, g: 'cyc_g.G' = cyc_g.G()) -> None:
        self.n = g.n + 1
