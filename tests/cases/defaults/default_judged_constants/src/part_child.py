# A child dataclass reads its parent's judged defaults, written in another
# module, in its own `__init__`.
from dataclasses import dataclass
from tpy import int64
from part_parent import Parent


@dataclass
class Child(Parent):
    r: int64 = 2


def main() -> None:
    c = Child(r=5)  # tpyc: ok
    print("child", c.p, c.q, c.r, float(c.f), float(Child().f))
