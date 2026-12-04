# `Send[_]` filled with a class that is not Send is refused as `Send[C]`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from tpy import Send, int32
from tplib.rc import Rc


class C:
    r: Rc[int32]

    def __init__(self) -> None:
        self.r = Rc.new(1)


def main() -> None:
    c = C()
    x: Send[_] = c  # tpyc: error(/`Send\[C\]`: 'C' is not Send/)
    print(x.r.get())


main()
