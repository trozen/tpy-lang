__tpy__ = {"mod": "native",
           "cpp_namespace": "tpystd::tpy"}
from .._bootstrap._decorators import readonly, pure, Own
from .._bootstrap._extern import native, builtin_function


# Nothing uses it: the import of a name is what makes this module part of a program.
@builtin_function("tpy.copy")
def copy[T](x: T) -> Own[T]: ...


@native("tpy::len_truth")
@pure
def len_truth[T](n: readonly[T], /) -> bool: ...
