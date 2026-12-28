# An object made in a loop and kept past its iteration would have to be copied out, which a
# class with `__del__` does not allow: the warning offers no `copy()`.
from tpy import int32


class Closes:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        pass


def main() -> None:
    keep = Closes(0)
    for i in range(2):
        t = Closes(i)
        keep = t  # tpyc: warning(/both names share its storage$/)
    print(keep.k)


main()
