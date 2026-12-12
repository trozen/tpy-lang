# A name a macro builds that its module, its macro_deps and builtins do not
# define is refused.
from em import ref_missing


def main() -> None:
    print(ref_missing())  # tpyc: error(/builds the name 'undefined_helper' directly/)


main()
