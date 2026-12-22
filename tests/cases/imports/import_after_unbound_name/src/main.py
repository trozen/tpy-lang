# An import of a name no earlier statement leaves bound is no rebinding: a
# handler's `except ... as e` is deleted where the handler ends, a bare
# annotation binds nothing, and neither does a walrus in a skipped operand
# or an assignment in a dead `if False:` arm.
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

# `False and ...` skips the walrus, so `w` is unbound when the import runs.
skipped = False and (w := 1)
from q import y as w  # tpyc: ok

# A dead `if False:` arm binds nothing at run time, so the import is the
# only binding of `d`.
if False:
    d = 1
from q import y as d  # tpyc: ok

print("except_as", e)
print("bare_annotation", x)
print("skipped_walrus", w, skipped)
print("dead_arm", d)
