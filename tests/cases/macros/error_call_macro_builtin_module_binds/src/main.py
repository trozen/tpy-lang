# ctx.builtin("len") in a macro module that binds `len` itself is refused:
# its CPython fallback could not call the builtin.
from bm import own_len


def main() -> None:
    print(own_len([1, 2]))  # tpyc: error(/ctx.builtin\('len'\): macro module 'bm' binds 'len' itself, so its CPython fallback may not call the builtin/)


main()
