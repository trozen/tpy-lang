# A @readonly method cannot run a @readonly(False) base method through
# super(): the receiver is readonly and the base is not declared readonly.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import readonly
from base import Base


class D(Base):
    def __init__(self, x: int) -> None:
        super().__init__(x)

    @readonly
    def f(self) -> int:
        return super().get()  # tpyc: error(/'Base.get' is declared @readonly\(False\), so it does not run on a readonly receiver; 'self' is readonly because 'f' takes a readonly receiver/)


print(D(3).f())
