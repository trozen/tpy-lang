# An import of a name no earlier statement leaves bound is no rebinding: a
# handler's `except ... as e` is deleted where the handler ends, and a bare
# annotation binds nothing.
def fail() -> int:
    raise ValueError("handled")


try:
    fail()
except ValueError as e:
    pass
from q import y as e  # tpyc: ok

if True:
    x: int
from q import y as x  # tpyc: ok

print("except_as", e)
print("bare_annotation", x)
