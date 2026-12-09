# A default's names keep the referents its judge resolved where it is
# written, and each slot it fills holds its own analyzed value: a generic
# class's own constant at every slot and call, constants named `self`.
from typing import Final, overload
from tpy import int32, int64
import part_frames
import part_siblings
import part_tuple
import part_tuple_dotted
import part_float
import part_enum
import part_scope
import part_factory

# A module constant named like the field initializer's receiver.
self: Final[int32] = 17


class Box[T]:
    K: Final[int32] = 4
    # The class's own constant at a field, bare and under a widening
    # constructor: `Box<T>::K` in the class's declarations.
    v: int32 = K  # tpyc: ok
    w: int64 = int64(K)  # tpyc: ok

    def __init__(self) -> None:
        pass

    def get(self, x: int32 = K, y: int32 = 0) -> int32:  # tpyc: ok
        return x + y

    def wide(self, x: int64 = int64(K), y: int32 = 0) -> int64:  # tpyc: ok
        return x + y

    # A parameter named like the constant: the default is the class's K.
    def same(self, K: int32 = K) -> int32:  # tpyc: ok
        return K

    # A parameter named like the class beside a default reading the
    # class's constant: the default is spelled from the root namespace.
    def named(self, Box: int32 = 1, x: int32 = K) -> int32:  # tpyc: ok
        return Box + x

    @staticmethod
    def make(x: int32 = K, y: int32 = 0) -> int32:  # tpyc: ok
        return x + y

    # A short @overload stub omits `b`: its copy binds the class's K.
    @overload
    def ov(self, a: int32) -> int32: ...
    @overload
    def ov(self, a: int32, b: int32) -> int32: ...
    def ov(self, a: int32, b: int32 = K) -> int32:  # tpyc: ok
        return a + b


class Child(Box[int32]):
    pass


# A keyword fill in another generic body: the constant of `Box[U]`.
def helper[U](b: Box[U]) -> int32:
    return b.get(y=1)  # tpyc: ok


class NBox[A: int]:
    K: Final[int32] = 9

    def f(self, x: int32 = K, y: int32 = 0) -> int32:
        return x + y


class NHelper[M: int]:
    # A keyword fill over a class bound at an integer type parameter: the
    # constant of `NBox[M]`, as the explicit `b.f(b.K, 1)` reads it.
    def run(self, b: NBox[M]) -> int32:
        return b.f(y=1)  # tpyc: ok

    def run_twin(self, b: NBox[M]) -> int32:
        return b.f(b.K, 1)


class Selfish:
    # A class constant named `self`, read at a field and a parameter.
    self: Final[float] = 4.5
    x: float = self  # tpyc: ok

    def __init__(self) -> None:
        pass

    def get(self, v: float = self) -> float:  # tpyc: ok
        return v


class ModSelf:
    # The module's `self`, not the object being constructed.
    x: int32 = self  # tpyc: ok

    def __init__(self) -> None:
        pass


def main() -> None:
    b = Box[int32]()
    print("box-field", b.v, b.w, "twin", b.K, int64(b.K))
    print("box-method", b.get(), b.get(y=1), b.wide(), b.wide(y=1),
          "twin", b.get(b.K, 1), b.wide(int64(b.K), 1))
    print("box-same", b.same(), b.same(9))
    print("box-named", b.named(), b.named(2, 3))
    print("box-static", Box[int32].make(), Box[int32].make(y=1),
          "twin", Box[int32].make(b.K, 1))
    print("box-overload", b.ov(1), b.ov(1, 2))
    print("box-helper", helper(b), "child", Child().get(y=3))
    nb = NBox[5]()
    print("int-param-fill", NHelper[5]().run(nb),
          "twin", NHelper[5]().run_twin(nb))
    s = Selfish()
    print("self-class", s.x, s.get(), "twin", Selfish.self)
    print("self-module", ModSelf().x, "twin", self)
    part_frames.main()
    part_siblings.main()
    part_tuple.main()
    part_tuple_dotted.main()
    part_float.main()
    part_enum.main()
    part_scope.main()
    part_factory.main()


main()
