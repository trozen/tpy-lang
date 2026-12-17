# Names a macro's output spells resolve where the output lands: a type
# parameter shadows a module alias of its name, and a builder-emitted def's
# local annotated with a generic recursive alias forms the alias's class.
from tpy import int32
from bodymac import MakeAliasLocal, forward

type T = str
type Tree[U] = U | list[Tree[U]]


def identity[U](x: U) -> U:
    return x


# The call macro's `identity[T](x)` names the function's `T`, not the alias.
def via_macro[T](x: T) -> T:
    return forward(x)  # tpyc: ok


# Its hand-written twin.
def via_twin[T](x: T) -> T:
    return identity[T](x)


class Holder[T]:
    def __init__(self) -> None:
        pass

    # A method: the class's `T` shadows the alias too.
    def get(self, x: T) -> T:
        return forward(x)  # tpyc: ok

    # A staticmethod: the class's `T`, though no `self` receiver.
    @staticmethod
    def sget(x: T) -> T:
        return forward(x)  # tpyc: ok

    # A classmethod: the same.
    @classmethod
    def cget(cls, x: T) -> T:
        return forward(x)  # tpyc: ok


# A plain def has no `T` of its own: the macro's `T` is the module alias.
def via_alias(x: str) -> str:
    return forward(x)  # tpyc: ok


# The builder emits a def whose local is a `Tree[int32]`.
def emitted_alias_local() -> int32:
    m = MakeAliasLocal()
    n = m.build()
    return n


def main() -> None:
    print("alias_shadow", via_macro[int32](7), via_twin[int32](7),
          Holder[int32]().get(8))
    print("alias_static", Holder[int32].sget(9), Holder[int32].cget(10),
          via_alias("alias"))
    print("emitted_alias_local", emitted_alias_local())
