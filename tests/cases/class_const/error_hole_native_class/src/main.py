# A bare `Final` on a @native class binds a C++ static: no value to take the
# type from.
# Restriction: LANGUAGE_FEATURES.md "Class-Level Final and ClassVar", Restrictions.
from typing import Final

from tpy.extern import native


@native
class BuildOpts:
    FLAG: Final  # tpyc: error(/a constant of a @native class has none/)
