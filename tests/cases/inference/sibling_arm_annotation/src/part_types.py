# sibling_arm_annotation: record, list and open-T locals beside a sibling
# arm's annotation (the generic instantiated at int and str), a readonly
# generic, and both arms annotated with a view.
from tpy import int32, readonly
from fixtures import A


def record_local(c: bool, src: A) -> None:
    # record: the unannotated arm aliases `src` through the declared slot.
    if c:
        r = src  # tpyc: ok
    else:
        r: A = A(0)
    r.n += 10
    print("record", src.n, r.n)


def list_local(c: bool, xs: list[int32]) -> None:
    # list: the unannotated arm aliases the parameter; the append after the
    # join reaches it.
    if c:
        ys = xs  # tpyc: ok
    else:
        ys: list[int32] = []
    ys.append(9)
    print("list", len(xs), len(ys))


def opt_generic[T](c: bool, xs: list[T]) -> int:
    # open T: the element binds the declared `T | None`.
    if c:
        p = xs[0]  # tpyc: ok
    else:
        p: T | None = None
    return 0 if p is None else 1


def list_generic[T](c: bool, xs: list[T], w: T) -> int:
    # open T, list: the alias through the declared `list[T]`.
    if c:
        ys = xs  # tpyc: ok
    else:
        ys: list[T] = []
    # The borrowed `w` lands in the list's owned storage: a reference `T` is
    # copied there as in the monomorphic twin, hedged at the body's own line
    # (docs/LANGUAGE_FEATURES.md "copy contract of a generic body").
    ys.append(w)  # tpyc: warning(/may copy T into owned storage/)
    return len(ys)


def ro_generic[T](xs: readonly[list[T]], keep: bool) -> bool:
    # readonly generic: both arms annotated, the readonly element fits.
    if keep:
        p: readonly[T] | None = xs[0]  # tpyc: ok
    else:
        p: readonly[T] | None = None
    return p is not None


def both_annotated(c: bool, sv: str) -> None:
    # both arms annotated: the local stays the view its sources allow.
    if c:
        label: str = sv
    else:
        label: str = "other"
    print("both", label)


def main() -> None:
    a = A(1)
    record_local(True, a)
    record_local(False, a)
    xs = [1, 2]
    list_local(True, xs)
    list_local(False, xs)
    print("opt_generic", opt_generic(True, [1, 2]), opt_generic(False, [1]),
          opt_generic(True, ["a"]), opt_generic(False, ["a"]))
    ns = [1]
    ss = ["a"]
    print("list_generic", list_generic(True, ns, 2), len(ns),
          list_generic(True, ss, "b"), len(ss),
          list_generic(False, ss, "c"), len(ss))
    print("ro_generic", ro_generic([1], True), ro_generic(["a"], False))
    both_annotated(True, "given")
    both_annotated(False, "given")
