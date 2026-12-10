# A scalar for head over a declared PARAMETER is one more store into it, as
# over a declared local (error_sibling_arm_annotation_lossy_head): float
# elements into the int32 parameter are refused.
from tpy import int32


def f(k: int32) -> None:
    for k in [1.5]:  # tpyc: error(/for-loop rebinds existing variable 'k' of type 'int32' with elements of type 'float'/)
        print(k)
    print(k)


f(3)
