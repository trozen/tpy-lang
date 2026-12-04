# An imported protocol bound to `_`: `_` names the protocol.
from __future__ import annotations

from tpy import int32

from kinds import Sized as _


class Two:
    def size(self) -> int32:
        return 2


def measure(s: _) -> int32:
    return s.size()


def main() -> None:
    print("protocol:", measure(Two()))
