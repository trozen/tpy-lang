# A `with` target into the str a later sibling arm declares, read after the
# `if`: the entered str is the declared type itself, so no conversion is
# claimed, but a value target into a slot another statement declares is not
# lowered yet -- a current limitation,
# BUGS.md#with-existing-scalar-target-rejected.
class SM:
    def __enter__(self) -> str:
        return "hi"

    def __exit__(self, a: None, b: None, c: None) -> None:
        pass


def h(c: bool) -> None:
    if c:
        with SM() as s:  # tpyc: error(/a `with` target that writes 's', a variable another statement declares, is not yet supported/)
            print(s)
    else:
        s: str = "a"
    print(s)


h(True)
h(False)
