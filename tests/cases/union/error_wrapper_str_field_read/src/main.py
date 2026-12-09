# A `str` field read at a recursive-alias wrapper parameter is refused: only
# a number, bool, char or a Final str read builds the wrapper from a read.
type S = str | list[S]


def show(x: S) -> str:
    if isinstance(x, str):
        return x
    return "list"


class C:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def main() -> None:
    c = C("nm")
    # The subject: the field's view has no row building the wrapper.
    print("field", show(c.name))  # tpyc: error(/not yet supported by C\+\+ code generation \(stmt.expr_stmt:call.arg_shape.union\)/)


main()
