# A @function_macro deduces the type of string-literal bool locals: it retypes
# each `x = "true"/"false"` local as bool and rewrites the RHS to a bool
# literal, so the mutated body type-checks and runs. Proves annotate_local +
# replace_expr end-to-end, for a single local and a tuple assignment's targets.
from boolmod import bool_locals


@bool_locals
def pick(use_first: bool) -> bool:
    yes = "true"
    no = "false"
    return yes if use_first else no


# The targets of a tuple assignment are retyped the same way.
@bool_locals
def pick_pair(use_first: bool) -> bool:
    yes, no = "true", "false"  # tpyc: ok
    return yes if use_first else no


def main() -> None:
    print(1 if pick(True) else 0)
    print(1 if pick(False) else 0)
    print(1 if pick_pair(True) else 0)
    print(1 if pick_pair(False) else 0)


main()
