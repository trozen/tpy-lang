# A bare `Final` local keeps the function-local `Final` refusal.
# Tracked: BUGS.md#final-local-rejected.
from typing import Final


def h() -> None:
    L: Final = 3  # tpyc: error(/Final can only be used at module level/)
    print(L)


h()
