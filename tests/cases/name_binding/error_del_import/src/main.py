# A module-level `del` of an explicitly imported name after its import is
# refused at the `del`: the import is the name's one definition.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
import os

print(os.sep)
del os  # tpyc: error(/'os' is defined by 'import os' on line 4; a module-level definition cannot be deleted/)
