# A tuple loop variable rebound in the body while a name still refers to an
# element it was given: the loop variable aliases the container's element, so
# a rebind would overwrite the container's element -- refused at the rebind as
# its scalar twin is, since the tuple holds a reference object
# (BUGS.md#scalar-loop-var-rebind-rejects).
from tpy import Own, int32


class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


def pair(n: int32) -> Own[tuple[Box, Box]]:
    return (Box(n), Box(n + 1))


def loop_var(items: list[tuple[Box, Box]]) -> None:
    for t in items:
        a = t[0]
        t = pair(9)  # tpyc: error(/Cannot reassign loop variable 't' of type 'tuple\[Box, Box\]'; assign to a new local variable instead/)
        a.n += 100
        print(a.n, t[0].n)


loop_var([(Box(1), Box(2))])
