# A package's object, function and class under the name of a submodule: one
# object by every path, and the class in every type position.
from typing import Iterator

import conf
import conf.config as settings
import kit
import kit.C as Direct
import kit.sub as own
from conf import config, show
from kit import C, Fault, sub, twice  # tpyc: ok
from relay import C as Relayed


class Wide(kit.C):  # tpyc: ok
    def width(self) -> int:
        return self.n * 10


# The class by `import kit.C as Direct`, a base.
class Tall(Direct):  # tpyc: ok
    pass


def bump(c: C, d: kit.C) -> None:
    c.n += 1
    d.n += 1


def fails() -> str:
    try:
        raise kit.Fault("bad")
    except Fault as e:
        return e.text


def counts(c: C) -> Iterator[int]:
    while c.n > 0:
        yield c.n
        c.n -= 1


def main() -> None:
    # A write by either path is seen through the submodule.
    config.n = 5
    show()
    conf.config.n = 6
    show()
    settings.n += 1
    show()
    print("loaded", config.loads)
    # The package's own def, over the submodule it calls.
    print("def", sub(), kit.sub(), own())
    # The class the package took from its submodule `kit.C`.
    c = C(4)  # tpyc: type(C)
    twice(c)
    bump(c, c)
    print("class", c.n, isinstance(c, kit.C))
    w = Wide(2)
    twice(w)
    print("base", w.width(), "except", fails())
    t = Tall(4)
    t.n += 1
    print("relayed", t.n, isinstance(t, Relayed))
    print("generator", [n for n in counts(kit.C(3))])
    # The package's own class refers to itself by the shared name.
    f = Fault("x")
    print("own class", f.again().text)
