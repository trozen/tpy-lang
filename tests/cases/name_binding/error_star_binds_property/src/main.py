# The parser reads `@property` before it knows what the star brings.
# A documented restriction: CPython runs it.
from q import *


class C:
    @property  # tpyc: error(/'property' on line 7 is read as 'builtins.property', but 'from q import \*' \(line 3\) binds it to 'q.property'/)
    def v(self) -> int:
        return 1


print(C().v)
