# ctx.caller_ref() of a name the calling module does not bind is refused.
from em import ref_unbound


def main() -> None:
    ref_unbound()  # tpyc: error(/macro 'ref_unbound' names 'nowhere' through ctx.caller_ref\(\), which the calling module does not bind/)


main()
