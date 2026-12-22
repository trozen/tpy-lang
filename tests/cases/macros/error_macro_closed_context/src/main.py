# A macro that uses the context another call's macro was handed, after that
# callback returned, is refused at its own call.
from ctxmac import first, second


def main() -> None:
    print(first())
    print(second())  # tpyc: error(/^macro 'second' uses the call context of 'first' after its callback returned; use the context passed to this callback$/)


main()
