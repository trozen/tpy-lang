# A loop head writes the local a sibling arm declares, but a loop that may
# run zero times leaves it unassigned, so the read after the `if` is
# refused (CPython raises UnboundLocalError on that path).
def f(c: bool, xs: list[float]) -> None:
    if c:
        for h in xs:
            pass
    else:
        h: float = 0.5
    print(h)  # tpyc: error(/variable 'h' may not be assigned at this point/)


f(True, [])
