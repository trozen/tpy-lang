# A scalar for head over a local a sibling arm declares takes only an
# element its plain assignment widens losslessly: float elements into the
# declared int32 are refused.
from tpy import int32


def f(c: bool) -> None:
    if c:
        for k in [1.5, 2.5]:  # tpyc: error(/for-loop rebinds existing variable 'k' of type 'int32' with elements of type 'float'/)
            print(k)
    else:
        k: int32 = 1
    print(k)


f(True)
