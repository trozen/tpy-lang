# A guard walrus beside an annotation in another case of the SAME match is
# refused as a later annotation, while CPython runs it
# (BUGS.md#match-guard-walrus-sibling-annotation); a sibling `if` arm's
# annotation is honored (sibling_arm_annotation part_match_try).
from tpy import int32


def f(k: int32) -> None:
    match k:
        case 1 if (x := 1) > 0:
            print(x)
        case _:
            x: float = 2.5  # tpyc: error(/'x' is already bound at line 9; an annotation goes on the first binding/)
    print(x)


f(1)
