# A member-value default at an owned recursive-alias parameter is refused,
# as the explicit argument `own_dflt(4)` is (BUGS.md#own-recursive-alias-member-default-rejects).
from tpy import Own, int32
from fixtures import Expr


# The subject: the default lands as the explicit argument and is refused alike.
def own_dflt(x: Own[Expr] = 4) -> Own[Expr]:  # tpyc: error(/not yet supported by C\+\+ code generation \(default:call.arg_shape.own_union\)/)
    return x


def plain(x: Expr) -> int32:
    if isinstance(x, list):
        return len(x)
    return 11


def main() -> None:
    print(plain(own_dflt()))


main()
