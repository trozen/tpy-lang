# An import, then a native_global declaration of the same name: the
# declaration rebinds the name like a plain assignment, so reads see the C
# global it names (DG_FrameCount), not the imported one (engine::score).
from tpy import int32
from tpy.extern import native_global
from native_stub import score
score: int32 = native_global("DG_FrameCount", binding="C")  # tpyc: ok


def main() -> None:
    print("import first:", score)
