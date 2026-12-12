# A macro call through a module alias: `s.m_id(x)` with `import hpkg.sub as
# s` names `hpkg.sub` (a longer package path is refused).
import hpkg.sub as s


def main() -> None:
    print("aliased package", s.m_id(5))  # tpyc: ok
