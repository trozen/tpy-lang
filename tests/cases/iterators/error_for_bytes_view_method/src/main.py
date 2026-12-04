# A `for` over a METHOD returning BytesView stays deferred, with the reason
# its free-function twin gives (`iter.call_bytes_result`): the uint8 loop
# variable has no admitted call source yet
# (BUGS.md#builtin-method-result-for-rejects).
from tpy import BytesView


class L:
    raw: bytes

    def __init__(self) -> None:
        self.raw = b"ab"

    def get(self) -> BytesView:
        return self.raw


def main() -> None:
    l = L()
    for c in l.get():  # tpyc: error(/iter.call_bytes_result/)
        print(c)


main()
