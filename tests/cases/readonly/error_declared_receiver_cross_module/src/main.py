# An imported plain method is refused on a readonly receiver, as it is in one
# module: its inferred C++ const is not its declaration.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import int32, readonly
from provider import Gauge


class Bundle:
    g: Gauge

    def __init__(self) -> None:
        self.g = Gauge(1)

    def __len__(self) -> int:
        return self.g.get()  # tpyc: error(/'Gauge.get' is not declared readonly .*'__len__' is implicitly readonly/)


print(len(Bundle()))
