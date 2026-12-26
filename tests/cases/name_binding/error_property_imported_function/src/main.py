# An imported function `property` is what `@property` applies, and a function
# is no decorator to TPy. A documented restriction: CPython runs it.
from q import property


class C:
    @property
    def v(self) -> int:  # tpyc: error(/Unknown function macro 'q.property'/)
        return 1


print(C().v)
