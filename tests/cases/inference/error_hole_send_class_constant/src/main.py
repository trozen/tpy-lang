# A class constant's `Send[_]` filled with a class that is not Send is
# refused as `ClassVar[Send[Token]]` is.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from __future__ import annotations

from typing import ClassVar

from tpy import Send
from tplib.rc import Rc


class Token:
    r: Rc[int]

    def __init__(self) -> None:
        self.r = Rc.new(1)


class Pool:
    DEFAULT: ClassVar[Send[_]] = Token()  # tpyc: error(/`Send\[Token\]`: 'Token' is not Send/)


print(Pool.DEFAULT.r.get())
