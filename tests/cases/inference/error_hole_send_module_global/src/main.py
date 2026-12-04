# A plain module global `Send[_]` filled with a class that is not Send is
# refused as `Send[Token]` is.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from __future__ import annotations

from tpy import Send
from tplib.rc import Rc


class Token:
    r: Rc[int]

    def __init__(self) -> None:
        self.r = Rc.new(1)


DEFAULT: Send[_] = Token()  # tpyc: error(/`Send\[Token\]`: 'Token' is not Send/)
print(DEFAULT.r.get())
