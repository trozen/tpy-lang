# In an @auto_readonly body a local declared mutable is refused in the const
# clone, where `self` is readonly; the unannotated local works in both.
from tpy import auto_readonly, int32


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class H:
    a: A

    def __init__(self) -> None:
        self.a = A(1)

    @auto_readonly
    def get(self) -> A:
        y: A = self.a  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in variable 'y' -- in an @auto_readonly body, drop the annotation/)
        return y


print(H().get().n)
