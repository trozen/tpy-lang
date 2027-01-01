__tpy__ = {"mod": "native",
           "cpp_namespace": "tpystd::tpy"}
from ._bootstrap import Own, readonly, pure, dispatch
from ._core import Comparable, Equatable, float32, int8, int32, int64, uint8, uint64, StrView, BytesView

__all__ = ["Own", "readonly", "pure", "dispatch", "Comparable", "Equatable", "float32", "int8", "int32", "int64",
           "uint8", "uint64", "StrView", "BytesView",
           "auto_readonly"]  # A word of the parser, as in the real library.
