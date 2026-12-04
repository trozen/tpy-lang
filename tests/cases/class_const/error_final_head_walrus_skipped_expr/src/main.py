# A walrus in a skipped operand of a statement that declares nothing (an
# expression statement here; a subscript store likewise) may rebind its
# target: a constant reading the name after it is refused, as after the
# declaration form, with the statement named as a possible rebinding.
from typing import Final
from builtins import float as conv

False and (conv := True)
K: Final = conv(2)  # tpyc: error(/'conv' may be rebound before this constant by the assignment on line 8/)
print(K)
