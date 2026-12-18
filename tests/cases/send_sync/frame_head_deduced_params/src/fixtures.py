# The object every section passes by lvalue: @nocopy, so a frame that copied
# it instead of binding the caller's object would not compile.
from tpy import int32, nocopy


@nocopy
class Job:
    def __init__(self, n: int32) -> None:
        self.n = n
