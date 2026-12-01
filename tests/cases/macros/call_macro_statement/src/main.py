# A call macro used as a statement whose expansion is a void call, or an
# @error_return call of any result, stands for that call: it compiles and
# renders as the written-out statement.
import part_flow
import part_shapes
import stmt_macros
from fixtures import sink
from stmt_macros import invoke, log, log_chain


class Logger:
    def __init__(self) -> None:
        # constructor: expands to `sink("ctor: built")`
        log("ctor: built")  # tpyc: ok

    def method(self) -> None:
        # method
        log("method: called")  # tpyc: ok


def free() -> None:
    # free function
    log("free: plain")  # tpyc: ok
    # a macro expanding to a macro call, followed to `sink(...)`
    log_chain("free: chain")  # tpyc: ok
    invoke("sink", "free: invoke")  # tpyc: ok
    # a dotted macro call
    stmt_macros.log("free: dotted")  # tpyc: ok
    lg = Logger()
    lg.method()


# module-level statement
log("module: top")  # tpyc: ok
free()
part_flow.main()
part_shapes.main()
