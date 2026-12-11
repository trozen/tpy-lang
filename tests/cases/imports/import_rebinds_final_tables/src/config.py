import os

debug = False
if os.environ.get("TPY_TEST_UNSET_FLAG") is not None:
    debug = True
