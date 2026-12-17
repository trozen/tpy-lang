# A @nocopy member rebinding a recursive-alias local is refused: the wrapper
# would copy it, as at the parameter declared so.
from tpy import Own, int32, nocopy, readonly


@nocopy
class NC:
    def __init__(self, n: int32) -> None:
        self.n = n


type NCNode = int32 | NC | list[NCNode]


def mk_nc() -> Own[NCNode]:
    return 1


def f(nc: NC) -> None:
    t: readonly[NCNode] = mk_nc()
    t = nc  # tpyc: error(/cannot copy non-copyable type 'NC' into NCNode variable 't'/)
    if isinstance(t, NC):
        print(t.n)


f(NC(5))
