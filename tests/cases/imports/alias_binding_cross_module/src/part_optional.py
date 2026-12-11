# `| None` over another module's recursive alias, under each spelling the rule
# reads: each names q's wrapper, so a mutation through it is seen.
from tpy import Own, readonly
import q
from qm import Maybe

type My = q.Tree


def put(x: q.Tree) -> None:
    if isinstance(x, list):
        x.append(1)
type Same = q.Tree


def push_rename(x: My | None) -> None:
    if x is not None:
        put(x)


def present_readonly(x: readonly[My] | None | None) -> str:
    return "none" if x is None else "some"


def push_twice(x: q.Tree | None | None) -> None:
    if x is not None:
        put(x)


def push_maybe(x: Maybe | None) -> None:
    if x is not None:
        put(x)


def held(x: Same | None) -> str:
    # q's Tree holds None: a held None is None.
    return "none" if x is None else "some"


def none_tree() -> Own[q.Tree]:
    return None


def optional_main() -> None:
    t: q.Tree = []
    push_rename(t)
    push_twice(t)
    push_maybe(t)
    print("optional spellings", t, present_readonly(t))
    print("held none", held(none_tree()), held(t))
