__tpy__ = {"mod": "native",
           "cpp_namespace": "tpystd::builtins"}
from .._bootstrap._decorators import readonly, pure, dispatch
from .._core._types import int32, Comparable, Equatable
from .._bootstrap._extern import native, cpp_template, builtin_type


@builtin_type("builtins.bytes")
@native("::tpy::Bytes")
class bytes(Comparable, Equatable):
    @native("tpy::__len__", function=True)
    @readonly
    @pure
    def __len__(self) -> int32: ...
    @dispatch
    @native("tpy::bytes_concat", function=True, transient=True, result={"self": "adopts"})
    @readonly
    def __add__(self, other: bytes) -> bytes: ...
    @cpp_template("{self} == {0}")
    @readonly
    @pure
    def __eq__(self, other: bytes) -> bool: ...
    @cpp_template("{self} < {0}")
    @readonly
    @pure
    def __lt__(self, other: bytes) -> bool: ...
    @native("tpy::ne", function=True, _hidden_from_operators=True)
    @readonly
    @pure
    def __ne__(self, other: bytes) -> bool: ...
    @native("tpy::le", function=True, _hidden_from_operators=True)
    @readonly
    @pure
    def __le__(self, other: bytes) -> bool: ...
    @native("tpy::gt", function=True, _hidden_from_operators=True)
    @readonly
    @pure
    def __gt__(self, other: bytes) -> bool: ...
    @native("tpy::ge", function=True, _hidden_from_operators=True)
    @readonly
    @pure
    def __ge__(self, other: bytes) -> bool: ...
