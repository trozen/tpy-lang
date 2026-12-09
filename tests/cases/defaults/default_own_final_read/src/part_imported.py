# Finals from another module at owned parameters: bare, through the module,
# through a class of the module, through a package path.
from tpy import Own, int32
from defs import N
import defs
import pkg.consts


# Free function, the default an imported Final; a keyword fill leaves it.
def kw(x: Own[int32] = N, y: int32 = 0) -> None:  # tpyc: ok
    print("imported-kw", x, y)


# Generic: the default a Final read through its module or its class.
def use_mod[T](hint: T, x: Own[T] = defs.K) -> Own[T]:  # tpyc: ok
    return x


def use_cls[T](hint: T, x: Own[T] = defs.Cls.N) -> Own[T]:  # tpyc: ok
    return x


# A package module's Final as the default.
def use_pkg(x: Own[int32] = pkg.consts.P) -> None:  # tpyc: ok
    print("package", x)


def main() -> None:
    kw(y=1)  # tpyc: ok
    kw(N, 2)  # tpyc: ok
    print("generic-mod", use_mod(1), use_mod(1, defs.K))  # tpyc: ok
    print("generic-cls", use_cls(int32(1)), use_cls(int32(1), defs.Cls.N))  # tpyc: ok
    use_pkg()
    use_pkg(pkg.consts.P)  # tpyc: ok
