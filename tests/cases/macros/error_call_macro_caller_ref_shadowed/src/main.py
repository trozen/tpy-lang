# A macro naming the caller module's `sink` through ctx.caller_ref() is
# refused where a local `sink` shadows it at the call (docs/MACRO_DESIGN.md
# "Names", TODO.md "Macro references carry their binding").
from logm import log


def sink(msg: str) -> None:
    print("sink:", msg)


def main() -> None:
    sink = 3
    log("x")  # tpyc: error(/macro 'log' names the caller's module-level 'sink' through ctx.caller_ref\(\), which a local binding at the call shadows/)
    print(sink)


main()
