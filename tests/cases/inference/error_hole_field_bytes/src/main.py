# A `bytes` literal is no default a field's `_` takes (nor a spelled
# `bytes` field), so the type must be written.
class C:
    v: _ = b"abc"  # tpyc: error(/takes its type from its default, which for now must be an int, float, bool or str literal/)

    def __init__(self) -> None:
        pass


print(C().v)
