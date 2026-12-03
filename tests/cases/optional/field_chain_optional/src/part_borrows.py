# Sema's scope-based borrow checker sees the borrow a chain binding takes:
# replacing a link the binding reads through warns, as at one hop. The
# warning names the link, not the leaf
# (BUGS.md#mir-chain-overwrite-warning-names-link), and fires though nothing
# is read through the stale local after the write
# (BUGS.md#borrow-warning-not-last-use-aware).
from fixtures import Mid, Holder


def link_replace(h: Holder) -> None:
    r = h.m.r
    r.v = 50
    h.m = Mid(60)  # tpyc: warning(/Mutation of 'h.m' while borrowed/)
    print("borrow link", h.m.r.v)


def opt_link_clear(h: Holder) -> None:
    if h.o is not None:
        q = h.o.q
        if q is not None:
            q.v = 3
            print("borrow opt", q.v)
        h.o = None  # tpyc: warning(/Mutation of 'h.o' while borrowed/)
    print("borrow opt", h.o is None)


def main() -> None:
    link_replace(Holder(1))
    opt_link_clear(Holder(2))
