__tpy__ = {"mod": "native", "cpp_namespace": "host", "includes": ["native_types.hpp"]}
from tpy.extern import native
from pkg.area import Shape


@native
def widen(s: Shape) -> None: ...
