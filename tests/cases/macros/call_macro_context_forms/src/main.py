# What a call macro reads besides its arguments' syntax: the enclosing
# definition's first parameter (name and declared type) and whether an
# argument is static string storage. Argument types are not among them:
# a choice by type belongs in a @resolver_macro.
import part_slots
import part_review


def main() -> None:
    part_slots.main()
    part_review.main()


main()
