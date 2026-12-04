# A dataclass `field(default=...)` does not give a `_` field type its value yet.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Point:
    x: _ = field(default=3)  # tpyc: error(/field 'x' takes its type from its default, and a field\(...\) default does not give it one yet/)


def main() -> None:
    print(Point().x)


main()
