# The other member of part_enum_adapter's import cycle.
import part_enum_adapter


def tag() -> str:
    return part_enum_adapter.Color.BLUE.name
