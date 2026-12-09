# A tuple constant bound to `vendor::actual`; `vendor::K` is a decoy the
# binding's own name would spell.
__tpy__ = {"mod": "native", "cpp_namespace": "vendor", "includes": ["native_types.hpp"]}
from typing import Final
from tpy import int32
from tpy.extern import native_global

K: Final[tuple[int32, int32]] = native_global("vendor::actual")
