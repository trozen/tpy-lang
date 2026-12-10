# A class macro on a @native class may add bodied methods: `@dataclass`
# (frozen) on a native class is accepted, its generated methods admitted
# where a regular class's stubs are refused.
__tpy__ = {"includes": ["native_types.hpp"]}
from dataclasses import dataclass
from tpy import int32
from tpy.extern import native


@dataclass(frozen=True)
@native("my::P")
class P:  # tpyc: ok
    n: int32


def main() -> None:
    print("ok")


main()
