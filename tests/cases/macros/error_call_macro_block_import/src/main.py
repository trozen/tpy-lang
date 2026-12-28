# A block holds no `import`; a macro names a module through `macro_deps`.
# The error in the quoted code names the macro.
from bm import root


def main() -> None:
    root(4.0)  # tpyc: error(/macro 'root': imports are only supported at the top level of a module/)


main()
