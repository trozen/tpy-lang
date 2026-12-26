__tpy__ = {"mod": "native",
           "cpp_namespace": "tpystd::builtins"}
from .._bootstrap._extern import native, builtin_type


@builtin_type("builtins.bool")
@native("bool")
class bool: ...
