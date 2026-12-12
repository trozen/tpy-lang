# A resolver macro reached through a package path is refused as a call
# macro is, the message naming it a resolver (the twin of
# error_call_macro_package_path).
import rpkg.sub
import rpkg as p


def ident(x: int) -> int:
    return x


def main() -> None:
    print(p.sub.q_id(5))  # tpyc: error(/resolver macro 'q_id' is reached through the package path 'p.sub'; import its module and call it as 'module.q_id\(...\)'/)


main()
