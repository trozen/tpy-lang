# The half of part_import_cycle's cycle that imports the native_global back.
from part_import_cycle import optind  # tpyc: ok


def imported() -> str:
    return "imported"
