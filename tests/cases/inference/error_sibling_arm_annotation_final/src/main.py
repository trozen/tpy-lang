# A module-level `Final` annotation in one arm declares the global for its
# sibling arm too, whose string store does not fit the declared int.
from typing import Final

flag = len("ab") == 2
if flag:
    x = "hello"  # tpyc: error(/Assignment to 'x' is incompatible with later annotation 'int' at line 9/)
else:
    x: Final[int] = 1
print(x)
