# A `*sink` parameter shadows the caller module's `sink` a macro names
# through ctx.caller_ref(), as a named parameter does (TODO.md "Macro
# references carry their binding").
from logm import log


def sink(msg: str) -> None:
    print("sink:", msg)


def run(*sink: int) -> None:
    log("x")  # tpyc: error(/macro 'log' names the caller's module-level 'sink' through ctx.caller_ref\(\), which a local binding at the call shadows/)


run(1)
