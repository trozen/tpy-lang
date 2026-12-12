# ast.fresh_tmp in class and function macros: a class macro's name is a
# member at once, apart from the generated members a base inherits it; a
# handle kept across modules is named in each.
from tpy import int32
from nmk import add_get, attach, use_seeded, with_local
from ndep import Base
from nstar import seed


@attach
class C:
    def __init__(self) -> None:
        pass


# an imported base's generated member holds the method's first spelling;
# both classes get a `go` (the child's hides the base's, warned)
@attach
class Child(Base):  # tpyc: warning(/Method 'Child.go' hides 'Base.go'/)
    def __init__(self) -> None:
        super().__init__()


@add_get
class Foo:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


@with_local
def read(y: int32) -> int32:
    return y


# a class macro's name, kept and written here by a function macro
@use_seeded
def run_seeded(t: int32) -> int32:
    return t


def main() -> None:
    # class macro: a generated method name, called by `go`
    C().go()  # tpyc: ok
    ch = Child()
    ch.go()  # tpyc: ok
    Base().go()  # tpyc: ok
    print("class parameter", Foo(1).get(42))  # tpyc: ok
    # one handle used by the macro in `nstar.seed` and here
    print("function kept handle", seed(), read(99))  # tpyc: ok
    print("class handle elsewhere", run_seeded(99))  # tpyc: ok


main()
