# A module that binds `_` to a type (an import of an enum or a class, a
# `type _ = ...` alias) names that type with `_`, as with any other name;
# here an imported enum, and in the parts a class, a protocol, an alias and
# re-exported types imported under a new name.
from __future__ import annotations

from kinds import Color as _

import part_alias
import part_class
import part_protocol
import part_reexport


# `_` is the enum `Color` in the parameter and the result.
def same(c: _) -> _:
    return c


def main() -> None:
    c: _ = _.BLUE
    print("enum:", same(c) == _.BLUE, same(_.RED))
    part_class.main()
    part_alias.main()
    part_protocol.main()
    part_reexport.main()


main()
