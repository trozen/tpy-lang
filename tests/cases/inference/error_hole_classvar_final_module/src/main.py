# `ClassVar[Final[_]]` outside a class fills the hole both wrappers hold and
# is refused as the spelled `ClassVar[Final[int32]]`.
from typing import ClassVar, Final

X: ClassVar[Final[_]] = 3  # tpyc: error(/Type mismatch in variable 'X': expected ClassVar\[Final\[int32\]\], got int/)
print(X)
