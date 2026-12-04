# A module `type _ = ...` alias makes `_` an alias name, so an isinstance()
# operand `_` gets the alias refusal its spelled twin `type T = ...` gets,
# not the hole's "needs a value" text (LANGUAGE_FEATURES "`_` wildcard type
# arguments").
from tpy import int32

type _ = int32 | str


def check(x: int32 | str | float) -> bool:
    return isinstance(x, _)  # tpyc: error(/does not accept the union alias '_'/)


def main() -> None:
    print(check(1))


main()
