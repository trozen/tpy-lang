# A setter with `self: Own[Self]` cannot take the `self` another method is lent:
# the consuming method's refusal, naming the property.
# (A documented restriction: docs/LANGUAGE_FEATURES.md, Consuming Methods.)
from typing import Self
from tpy import int32, Own


class H:
    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self: Own[Self], v: int32) -> None:
        pass

    def go(self) -> None:
        self.p = 1  # tpyc: error(/Cannot call consuming method 'p' on 'self'/)


H().go()
