# A class constant whose initializer names a type parameter that is also a
# module-level Final is refused: inside the class body the name is the type
# parameter (CPython reads the TypeVar there too), so the constant would
# depend on the type argument. Workaround: rename the type param.
from typing import Final
from tpy import int32


BASE: Final[int32] = 100


class Container[BASE]:
    THRESHOLD: Final[int32] = BASE  # tpyc: error(/class constant 'THRESHOLD' on generic class 'Container' references type parameter 'BASE' in its initializer/)
