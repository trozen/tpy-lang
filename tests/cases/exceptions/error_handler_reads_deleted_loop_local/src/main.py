# A local a loop body bound and a finally deleted is unbound in a later
# handler: the delete takes the loop's assignment credit too.


def f(c: bool) -> None:
    for i in [1, 2]:
        x = i
    try:
        pass
    finally:
        print(x)
        del x
    try:
        if c:
            raise ValueError("boom")
    except ValueError:
        print(x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f(True)
