# What the sections share.
from tpy import int32


# Reuses the storage a destroyed string would have left behind.
def churn() -> int32:
    xs = [str(i) + "#" * 50 for i in range(20)]
    return len(xs)
