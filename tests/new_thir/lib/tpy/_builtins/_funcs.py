__tpy__ = {"mod": "native",
           "cpp_namespace": "tpystd::builtins"}
from .._typing import Sized
from .._bootstrap._decorators import readonly, pure
from .._core._types import int32
from .._bootstrap._extern import native


@pure
@readonly
@native("tpy::__len__")
def len(obj: readonly[Sized], /) -> int32: ...
