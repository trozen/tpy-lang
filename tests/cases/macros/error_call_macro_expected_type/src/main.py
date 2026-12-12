# A call macro expands before analysis and cannot see the type its call's
# destination declares: reading ctx.expected_type is an error, even at a
# declared slot (a @resolver_macro chooses by type instead).
from polymac import poly


def main() -> None:
    b: bool = poly("true")  # tpyc: error(/macro 'poly' reads ctx.expected_type: call macros expand before analysis and cannot see types; choose by type in a @resolver_macro/)
    print(b)


main()
