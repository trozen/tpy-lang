# Module-qualified construction (`import mod` then `mod.TD(...)`) of a
# TypedDict whose field has a default.
import td_fixtures


def main() -> None:
    # The construction under test: lowers as the bare-name spelling does.
    lim = td_fixtures.Limits(lo=2, hi=7)
    print("qualified", lim["lo"], lim["hi"])
