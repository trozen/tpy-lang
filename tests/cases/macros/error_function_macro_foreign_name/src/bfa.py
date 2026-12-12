# A module whose function two function macros rewrite: one writes a
# generated name, the other keeps it.
from bm import grab, mint


@grab
@mint
def seed() -> int:
    return 9
