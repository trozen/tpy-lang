from tpy import ValueType, int64
import cyc_f


class G(ValueType):
    n: int64

    def __init__(self, f: 'cyc_f.F' = cyc_f.F()) -> None:  # tpyc: error(/Default value of parameter 'g' of 'F.__init__' needs itself: F.__init__ -> G.__init__ -> F.__init__; pass 'g' in that call/)
        self.n = f.n + 2
