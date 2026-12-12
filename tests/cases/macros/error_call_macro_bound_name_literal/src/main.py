# A call macro may bind only a generated name: a comprehension variable
# spelled as text in a quote is refused.
from bm import bind_literal


def main() -> None:
    print(bind_literal(3))  # tpyc: error(/call macro 'bind_literal' binds the name 't' directly; paste an argument, or use ctx.caller_ref \/ ctx.module \/ ctx.builtin \/ ast.fresh_tmp/)


main()
