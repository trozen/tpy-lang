# Import cycle: part_import_cycle_back imports this module's imported
# native_global while this module is still running, after the import bound
# it; CPython completes the import, so TPy must not warn it is only declared.
# The back half's name sorts after this one's: a cycle peer's turn coming
# first does not find the re-exported variable yet
# (BUGS.md#cycle-peer-variable-reexport-not-found).
from cycle_rt import optind
import part_import_cycle_back


def main() -> None:
    print("cycle:", part_import_cycle_back.imported())
