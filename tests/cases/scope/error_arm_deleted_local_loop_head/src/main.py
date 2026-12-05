# A local declared and deleted in one `if` arm is out of scope at a later `for`
# head: the read after the loop is refused (BUGS.md#loop-head-rebind-read-after-refused).


def f(c: bool) -> int:
    if c:
        return 0
    else:
        x = 1
        del x
    for x in [10, 20]:
        pass
    return x  # tpyc: error(/variable 'x' may not be assigned at this point/)


print(f(False))
print(f(True))
