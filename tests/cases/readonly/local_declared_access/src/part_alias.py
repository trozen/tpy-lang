# A declared recursive-alias local bound from a list copies it, warned at every
# binder as at the parameter (copy semantics intended: reads only).
from tpy import Own, int32, readonly


type Tree = int32 | list[Tree]
type GTree[T] = T | list[GTree[T]]


def mk_tree() -> Own[Tree]:
    return [1, 2]


def rebind(xs: list[Tree], c: bool) -> None:
    # rebind: the declared local is rebound from the member list.
    t: readonly[Tree] = mk_tree()
    if c:
        t = xs  # tpyc: warning(/copies list\[Tree\] into Tree variable 't'/)
    if isinstance(t, list):
        print("alias_rebind", len(t))


def walrus(xs: list[Tree]) -> None:
    # walrus: the member list rebinds the declared local.
    t: readonly[Tree] = mk_tree()
    if isinstance((t := xs), list):  # tpyc: warning(/copies list\[Tree\] into Tree variable 't'/)
        print("alias_walrus", len(t))


def unpack(xs: list[Tree]) -> None:
    # unpack: a tuple element is the member list.
    t: readonly[Tree] = mk_tree()
    t, k = xs, 1  # tpyc: warning(/copies list\[Tree\] into Tree variable 't'/)
    if isinstance(t, list):
        print("alias_unpack", len(t), k)


def mutable_twin(xs: list[Tree]) -> None:
    # the mutable spelling copies as the readonly one does.
    t: Tree = mk_tree()
    t = xs  # tpyc: warning(/copies list\[Tree\] into Tree variable 't'/)
    if isinstance(t, list):
        print("alias_mutable", len(t))


def generic_param[T](a: T) -> None:
    # an open `T` member: the copy is decided per instantiation.
    t: readonly[GTree[T]] = a  # tpyc: warning(/may copy T into GTree\[T\] variable 't'/)
    print("alias_generic_t", t == t)


def generic_list[T](a: list[GTree[T]]) -> None:
    # a list member of a generic alias copies at every instantiation.
    t: readonly[GTree[T]] = a  # tpyc: warning(/copies list\[GTree\[T\]\] into GTree\[T\] variable 't'/)
    print("alias_generic_list", t == t)


def concrete_twin(a: list[int32]) -> None:
    # the concrete twin of `generic_param` at `T = list[int32]`.
    t: readonly[GTree[list[int32]]] = a  # tpyc: warning(/copies list\[int32\] into GTree\[list\[int32\]\] variable 't'/)
    print("alias_concrete", t == t)


def main() -> None:
    xs: list[Tree] = [1, 2, 3]
    rebind(xs, True)
    walrus(xs)
    unpack(xs)
    mutable_twin(xs)
    generic_param([1])
    generic_param(4)
    gs: list[GTree[int32]] = [1]
    generic_list(gs)
    concrete_twin([1])
