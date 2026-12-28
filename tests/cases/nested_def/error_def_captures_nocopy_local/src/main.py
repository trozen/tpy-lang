# An escaping nested def over a local that cannot be copied is refused with its
# line, although it could move the local in: the `Callable` that holds the
# closure needs one that can be copied. Lambda twin: error_lambda_nocopy_snapshot.
from typing import Callable
from tpy import int32, nocopy


@nocopy
class Handle:
    fd: int32

    def __init__(self, fd: int32) -> None:
        self.fd = fd


def make() -> Callable[[], int32]:
    h = Handle(3)
    def read() -> int32:  # tpyc: error(/Escaping closure 'read' cannot capture 'h': it holds @nocopy type 'Handle', and a closure used as a 'Callable' must be copyable/)
        return h.fd
    return read


print(make()())
