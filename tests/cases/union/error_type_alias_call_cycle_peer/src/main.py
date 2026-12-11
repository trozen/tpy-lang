# Calling an import-cycle peer's scalar alias is the not-callable error.
import other
import peer

print(other.run())
