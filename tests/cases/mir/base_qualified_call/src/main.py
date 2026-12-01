# A base-qualified call (`super().m()`, `Base.m(self)`) is a member call on `self` that MIR sees:
# the callee it runs is published, so the body is covered and a conflict warns as its `self.m()` twin.
from part_conflicts import main as conflicts_main
from part_cross import main as cross_main
from part_dispatch import main as dispatch_main
from part_frames import main as frames_main
from part_generic import main as generic_main
from part_positions import main as positions_main


class Text:
    def __init__(self, s: str) -> None:
        self.s = s

    def view(self) -> str:
        # the str field is returned by copy, which TPy shows
        return self.s  # tpyc: warning(/returns a copy of str field 'self.s'/)

    def tag(self, k: int) -> int:
        return k + len(self.s)

    def pad(self, k: int = 3) -> int:
        return k + len(self.s)


class Bold(Text):  # tpyc: warning(/Method 'Bold.view' hides 'Text.view'/)  # expected static-dispatch warning
    # method: `super().m()` renders `this->Text::view()`
    def view(self) -> str:  # tpyc: mir(covered)
        return "*" + super().view() + "*"

    # unbound: `Base.m(self)` renders the same qualified call
    def plain(self) -> str:  # tpyc: mir(covered)
        return Text.view(self)

    # with args: both spellings beside the ordinary `self.m()` call
    def tagged(self) -> int:  # tpyc: mir(covered)
        return super().tag(2) + Text.tag(self, 3) + self.tag(4)

    # default-filled: the omitted argument is filled at the call (MIR verdict pinned)
    def padded(self) -> int:  # tpyc: mir(uncovered /unsupported owned-leaf expression/)
        return super().pad() + Text.pad(self)


def main() -> None:
    b = Bold("x")
    print("method:", b.view())
    print("unbound:", b.plain())
    print("args:", b.tagged())
    print("default:", b.padded())
    conflicts_main()
    frames_main()
    positions_main()
    dispatch_main()
    generic_main()
    cross_main()


main()
