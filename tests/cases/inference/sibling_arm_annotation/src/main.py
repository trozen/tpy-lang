# An annotation on one of the sibling arms that together first-bind a local
# types that local for the whole body (docs/LANGUAGE_FEATURES.md "One
# declared type per local"): every binder in every arm writes the one
# declared slot, whichever arm comes first. Only a literal test
# (`if False:`) removes an arm. Positions beyond the core live in parts.
# Sections print a declared float through arithmetic (`x / 2`): an int
# stored into it prints `3.0` where CPython prints `3` (numeric rule 2, a
# documented divergence whose warning is TODO.md "Warn where a reassignment
# converts a value into its declared type"), which the CPython run would
# report as a mismatch.
from tpy import int32
from fixtures import A
import part_positions
import part_frames
import part_match_try
import part_types
import part_binders_more
import part_joins


def fn_store_first(c: bool) -> None:
    # free function: the unannotated arm comes first and still stores
    # into the float the sibling arm declares.
    if c:
        x = 3  # tpyc: type(float)
    else:
        x: float = 2.5
    print("fn", x / 2)


def fn_annotation_first(c: bool) -> None:
    # free function, inverse: the annotated arm comes first.
    if c:
        x: float = 2.5
    else:
        x = 3  # tpyc: type(float)
    print("fn_ann_first", x / 2)


def ref_slot(c: bool, a: A) -> None:
    # A reference object reaches the one slot from the unannotated arm and
    # is mutated through it after the join.
    if c:
        p = a  # tpyc: ok
    else:
        p: A | None = None
    if p is not None:
        p.n += 1


def dead_arm(c: bool) -> None:
    # A literal-dead arm binds nothing: `y` stays the live arm's int.
    if False:
        y: float = 0.5
    else:
        y = 3  # tpyc: type(int32)
    if False and c:
        z: float = 0.5
    else:
        z = 4  # tpyc: type(int32)
    if not True:
        u: float = 0.5
    else:
        u = 5  # tpyc: type(int32)
    if True or c:
        w = 6  # tpyc: type(int32)
    else:
        w: float = 0.5
    match y:
        case 1 if False:
            v: float = 0.5
        case _:
            v = 7  # tpyc: type(int32)
    print("dead", y, z, u, w, v)


def analyzed_arm(c: bool) -> None:
    # A test only analysis decides (`1 == 2` is no bool literal) removes no
    # arm: the annotated arm still declares the float.
    if 1 == 2:
        x: float = 0.5
    else:
        x = 3  # tpyc: type(float)
    print("analyzed", x / 2)


def view_one_arm(c: bool) -> None:
    # The view the annotated arm binds dangles after `src += ...`: the
    # existing MIR warning names it (one annotated arm).
    src = "initial_very_long_string_avoid_sso_12345"
    if c:
        s: str = src
        src += "_mutated_suffix_to_reallocate_buffer"  # tpyc: warning(/frees the old value of 'src', but 's' still views it/)
        print("view_one", s)
    else:
        s = "lit"
    print("view_one", s)


def view_both_arms(c: bool) -> None:
    # The same with both arms annotated.
    src = "initial_very_long_string_avoid_sso_12345"
    if c:
        s: str = src
        src += "_mutated_suffix_to_reallocate_buffer"  # tpyc: warning(/frees the old value of 'src', but 's' still views it/)
        print("view_both", s)
    else:
        s: str = "lit"
    print("view_both", s)


def view_one_arm_rev(c: bool) -> None:
    # view_one_arm with the arms swapped: the literal arm first makes the
    # local owned, so nothing dangles (BUGS.md#str-sibling-arm-view-order).
    src = "initial_very_long_string_avoid_sso_12345"
    if not c:
        s = "lit"
    else:
        s: str = src
        src += "_mutated_suffix_to_reallocate_buffer"  # tpyc: ok
        print("view_one_rev", s)
    print("view_one_rev", s)


# module level: the unannotated arm's store converts into the declared float.
flag = len("ab") == 2
if flag:
    mx = 3  # tpyc: type(float)
else:
    mx: float = 0.5
print("mod", mx / 2)


def main() -> None:
    fn_store_first(True)
    fn_store_first(False)
    fn_annotation_first(True)
    fn_annotation_first(False)
    a = A(1)
    ref_slot(True, a)
    ref_slot(False, a)
    print("ref", a.n)
    dead_arm(True)
    analyzed_arm(True)
    # Only the arms that do not dangle run.
    view_one_arm(False)
    view_both_arms(False)
    view_one_arm_rev(True)
    view_one_arm_rev(False)
    part_positions.main()
    part_frames.main()
    part_match_try.main()
    part_types.main()
    part_binders_more.main()
    part_joins.main()


main()
