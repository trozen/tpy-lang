# A module the name-form case star-imports: a module-level expansion that
# mints a generated name.
from tpy import int32
from nm import m_keep

# a module-level expansion's helper and its local: generated names of this
# module
V = m_keep(5)


def val22() -> int32:
    return 22
