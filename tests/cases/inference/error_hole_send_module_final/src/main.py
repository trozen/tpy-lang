# A module `Final[Send[_]]` filled with a class that is not Send is
# refused as `Final[Send[Token]]` is.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from __future__ import annotations

from typing import Final

from tpy import Send
from tplib.rc import Rc


class Token:
    r: Rc[int]

    def __init__(self) -> None:
        self.r = Rc.new(1)


DEFAULT: Final[Send[_]] = Token()  # tpyc: error(/`Send\[Token\]`: 'Token' is not Send/)
print(DEFAULT.r.get())
