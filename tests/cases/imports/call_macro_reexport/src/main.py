# Call-macro re-export through a plain module. utils.py does
# `from dataclasses import dataclass` and `from struct import calcsize`;
# main consumes both via utils: the re-export chain reaches the class macro,
# the call macro and the builder macro alike.
from utils import dataclass, calcsize
from tpy import int32

@dataclass
class Pair:
    x: int32
    y: int32

p = Pair(int32(3), int32(4))
print(p.x, p.y, calcsize("<ii"))
