# Binds `C` to another module; the submodule `C` attaches only after
# `lpkg` finished, which is no rebinding by this statement.
import q as C  # tpyc: ok
