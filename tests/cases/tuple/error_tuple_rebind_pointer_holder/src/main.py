# A tuple loop variable rebound while a loop iterates one of its elements:
# refused at the rebind as its scalar twin is, since the tuple holds reference
# objects (BUGS.md#scalar-loop-var-rebind-rejects).
from tpy import Own, int32


def pair(n: int32) -> Own[tuple[list[int32], list[int32]]]:
    return ([n], [n + 1])


def iterated_element(items: list[tuple[list[int32], list[int32]]]) -> None:
    for t in items:
        for b in t[0]:
            t = pair(9)  # tpyc: error(/Cannot reassign loop variable 't' of type 'tuple\[list\[int32\], list\[int32\]\]'/)
            print(b, t[0][0])


iterated_element([([1], [2])])
