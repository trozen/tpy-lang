__tpy__ = {"mod": "native"}
# The overload set the log macro pastes every non-static hole into: a string
# is a deferred copy, a scalar passes as it is, anything else by address.
from tpy import Own, String, StrView, dispatch, float64, int32, int64
from tpy.extern import native
from log_infra import DeferredArg, DeferredStr


@dispatch
@native("mylog::defer_str")
def pack(s: str) -> Own[DeferredStr]: ...


@dispatch
@native("mylog::defer_str")
def pack(s: String) -> Own[DeferredStr]: ...


@dispatch
@native("mylog::defer_str")
def pack(s: StrView) -> Own[DeferredStr]: ...


@dispatch
@native("mylog::pass_val")
def pack(x: int32) -> int32: ...


@dispatch
@native("mylog::pass_val")
def pack(x: int64) -> int64: ...


@dispatch
@native("mylog::pass_val")
def pack(x: float64) -> float64: ...


@dispatch
@native("mylog::pass_val")
def pack(x: bool) -> bool: ...


@dispatch
@native("mylog::defer_arg")
def pack[T](x: T) -> Own[DeferredArg]: ...
