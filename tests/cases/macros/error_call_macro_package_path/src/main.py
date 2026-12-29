# A macro call through a package path longer than `module.macro` is refused:
# the macro lookup does not follow what each package of the path holds
# (BUGS.md#dotted-package-path-binding).
import bpkg.sub
import bpkg as p


def main() -> None:
    print(p.sub.m_id(5))  # tpyc: error(/call macro 'm_id' is reached through the package path 'p.sub'; import its module and call it as 'module.m_id\(...\)'/)


main()
