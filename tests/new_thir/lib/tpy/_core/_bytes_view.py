__tpy__ = {"mod": "native",
           "cpp_namespace": "tpystd::tpy"}
from .._bootstrap._decorators import readonly, pure
from ._types import Comparable, Equatable
from .._bootstrap._extern import native, cpp_template, builtin_type


@builtin_type("tpy.BytesView")
@native("::tpy::BytesView", borrowing_view=True)
class BytesView(Comparable, Equatable):
    @cpp_template("{self} == {0}")
    @readonly
    @pure
    def __eq__(self, other: BytesView) -> bool: ...
    @cpp_template("{self} < {0}")
    @readonly
    @pure
    def __lt__(self, other: BytesView) -> bool: ...
    @native("tpy::ne", function=True, _hidden_from_operators=True)
    @readonly
    @pure
    def __ne__(self, other: BytesView) -> bool: ...
    @native("tpy::le", function=True, _hidden_from_operators=True)
    @readonly
    @pure
    def __le__(self, other: BytesView) -> bool: ...
    @native("tpy::gt", function=True, _hidden_from_operators=True)
    @readonly
    @pure
    def __gt__(self, other: BytesView) -> bool: ...
    @native("tpy::ge", function=True, _hidden_from_operators=True)
    @readonly
    @pure
    def __ge__(self, other: BytesView) -> bool: ...
