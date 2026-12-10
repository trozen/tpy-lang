from tpy import int32
from roundmac import Make  # tpyc: error(/macro expansion did not settle after 16 rounds/)
# Macro expansion stops at its round limit with a located error when every
# emitted definition emits another one; the error is located at the
# fragment's own line number (BUGS.md#macro-fragment-diag-local-line).


def start() -> int32:
    b = Make()
    x = b.step()
    return x


print(start())
