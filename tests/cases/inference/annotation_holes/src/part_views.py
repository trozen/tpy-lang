# A view a hole's fill holds takes its owning class where a literal or
# comprehension position of the value supplies it; a view inside the type
# of anything else (a name, a call result, `[vs]`) keeps its type.
from tpy import Own, Send, StrView, Sync, int32

G: list[StrView] = []


class C[T]:
    def __init__(self, v: T) -> None:
        # Right to warn: at a reference `T` the field takes a copy of the
        # argument, where CPython's field shares it.
        self.v = v  # tpyc: warning(/may copy T/)


class Named:
    val: StrView

    def __init__(self, val: StrView) -> None:
        self.val = val


def rank(n: Named) -> int32:
    return len(n.val)


def make() -> Own[list[StrView]]:
    out: list[StrView] = []
    out.append("m")
    return out


# Container elements and dict values over a view own their strings, so the
# source's change after the binding does not show (a view would see "new").
def elements(xs: list[str]) -> None:
    saved: list[_ | None] = [xs[0].strip()]  # tpyc: type(/list\[str \| None\]/)
    saved_t: list[str | None] = [xs[0].strip()]
    d: dict[int, _ | None] = {0: xs[0].strip()}  # tpyc: type(/dict\[int, str \| None\]/)
    d_t: dict[int, str | None] = {0: xs[0].strip()}
    nested: list[list[_ | None]] = [[xs[0].strip()]]  # tpyc: type(/list\[list\[str \| None\]\]/)
    nested_t: list[list[str | None]] = [[xs[0].strip()]]
    plain: list[_] = [xs[0].strip()]  # tpyc: type(/list\[str\]/)
    plain_t: list[str] = [xs[0].strip()]
    xs[0] = "new"
    print("view elements:", saved, saved_t, d, d_t, nested, nested_t, plain, plain_t)


# A comprehension's element and a dict comprehension's value are built by
# the declaration too.
def comprehensions(xs: list[str]) -> None:
    ys: list[_] = [s.strip() for s in xs]  # tpyc: type(/list\[str\]/)
    ys_t: list[str] = [s.strip() for s in xs]
    dv: dict[int, _] = {i: s.strip() for i, s in enumerate(xs)}  # tpyc: type(/dict\[int, str\]/)
    dv_t: dict[int, str] = {i: s.strip() for i, s in enumerate(xs)}
    xs[0] = "new"
    print("view comprehensions:", ys, ys_t, dv, dv_t)


# An existing list keeps its element type: `ys` is `vs` (StrView elements),
# `zs` is `xs`, so an append through either shows in the original.
def existing(vs: list[StrView], xs: list[str]) -> None:
    ys: list[_] = vs  # tpyc: type(/list\[StrView\]/)
    zs: list[_] = xs  # tpyc: type(/list\[str\]/)
    ys.append("z")
    zs.append("c")
    print("view existing:", vs, xs)


# A whole `_` stores its value as the unannotated binding does: `u` aliases
# `tmp`, which a later rebind frees, so `u` owns like `u_t` (a view would
# print the freed buffer); a view parameter's alias stays a view.
def whole(xs: list[str], v: StrView) -> None:
    tmp = xs[0].strip()
    u: _ = tmp  # tpyc: type(str)
    u_t = tmp
    tmp = "a replacement longer than the small-string buffer" + xs[0]
    xs[0] = "new"
    w: _ = v  # tpyc: type(StrView)
    w_t = v
    print("view whole:", u, u_t, w, w_t, len(tmp))


# A select, a global and a call's list give existing lists: `tern`, `orr`,
# `glob` and `tp`'s element are `vs` / `G` (the append shows), `lst` and `mk`
# keep the StrView elements their call declares.
def selected(vs: list[StrView], ws: list[StrView], c: bool) -> None:
    tern: list[_] = vs if c else ws  # tpyc: type(/list\[StrView\]/)
    orr: list[_] = vs or ws  # tpyc: type(/list\[StrView\]/)
    glob: list[_] = G  # tpyc: type(/list\[StrView\]/)
    tp: tuple[_, int] = (vs, 1)  # tpyc: type(/tuple\[list\[StrView\], int\]/)
    lst: list[_] = list(vs)  # tpyc: type(/list\[StrView\]/)
    mk: list[_] = make()  # tpyc: type(/list\[StrView\]/)
    vs.append("z")
    G.append("g")
    mk.append("n")
    print("view selected:", tern, orr, glob, tp, lst, mk)


# An existing list inside a literal keeps its type and is copied, warned as
# the spelled `list[list[StrView]]` twin is; a user class keeps its argument.
def wrapped(vs: list[StrView], p: str) -> None:
    nest: list[list[_]] = [vs]  # tpyc: type(/list\[list\[StrView\]\]/) warning(/copies list\[StrView\]/)
    dv: dict[int, _] = {0: vs}  # tpyc: type(/dict\[int, list\[StrView\]\]/) warning(/copies list\[StrView\]/)
    cc: C[_] = C(p.strip())  # tpyc: type(/C\[StrView\]/)
    print("view wrapped:", nest, dv, cc.v)


# A whole `_` over the same values is the unannotated binding: it keeps the
# value's type and shares what it shares.
def whole_values(vs: list[StrView], ws: list[StrView], c: bool,
                 p: str) -> None:
    g: _ = G  # tpyc: type(/list\[StrView\]/)
    t: _ = vs if c else ws  # tpyc: type(/list\[StrView\]/)
    tp: _ = (vs, 1)  # tpyc: type(/tuple\[list\[StrView\], int32\]/)
    cc: _ = C(p.strip())  # tpyc: type(/C\[StrView\]/)
    vs.append("w")
    print("view whole values:", g, t, tp, cc.v)


# A bytes view built by the value owns its bytes, as a str one does.
def bytes_elements(bs: list[bytes]) -> None:
    saved: list[_ | None] = [bs[0][1:]]  # tpyc: type(/list\[bytes \| None\]/)
    bs[0] = b"zzzz"
    print("view bytes:", saved)


# A whole `_` over a select between a view and a built str stores it as
# the unannotated binding does; a literal or comprehension around a built
# view still owns it, so the change to `xs` after the binding does not show.
def whole_selects(v: StrView, p: str, xs: list[str], flag: bool) -> None:
    a: _ = v if flag else p.strip()  # tpyc: type(StrView)
    a_t = v if flag else p.strip()  # tpyc: type(StrView)
    o: _ = v or p.strip()  # tpyc: type(str)
    o_t = v or p.strip()  # tpyc: type(str)
    lst: _ = [xs[0].strip()]  # tpyc: type(/list\[str\]/)
    tp: _ = (xs[0].strip(), 1)  # tpyc: type(/tuple\[str, int32\]/)
    cm: _ = [x.strip() for x in xs]  # tpyc: type(/list\[str\]/)
    xs[0] = "new"
    print("view whole selects:", a, a_t, o, o_t, lst, tp, cm)


# Both arms of the select build the view, so the element owns it.
def both_arms_built(xs: list[str], c: bool) -> None:
    b: list[_ | None] = [xs[0].strip() if c else xs[1].strip()]  # tpyc: type(/list\[str \| None\]/)
    xs[0] = "new"
    print("view both arms:", b)


def width(s: StrView) -> int32:
    return len(s)


# A literal position owns the view it holds, whatever supplies it: a `min`
# over built views, and a select between record fields, which the spelled
# `StrView | None` element keeps as a view.
def copied_record(cs: list[Named], n: Named, flag: bool,
                  xs: list[str]) -> None:
    m: list[_ | None] = [min(xs[0].strip(), xs[1].strip(), key=width)]  # tpyc: type(/list\[str \| None\]/)
    xs[0] = "new"
    xs[1] = "newer"
    print("view copied built:", m)
    it = iter(cs)
    x: list[_ | None] = [min(it, key=rank).val if flag else n.val]  # tpyc: type(/list\[str \| None\]/)
    it_t = iter(cs)
    x_t: list[StrView | None] = [min(it_t, key=rank).val if flag else n.val]
    print("view copied record:", x, x_t)


# A field read at a literal position owns its string, of an existing
# object as of one the declaration builds.
def field_reads(v: StrView) -> None:
    obj = C(v)
    kept: list[_ | None] = [obj.v]  # tpyc: type(/list\[str \| None\]/)
    built: list[_ | None] = [C(v).v]  # tpyc: type(/list\[str \| None\]/)
    print("view field reads:", kept, built)


# An existing view at a literal or comprehension position owns a `str`
# copy, as the spelled `list[str]` twin takes one.
def literal_positions(v: StrView, vs: list[StrView], obj: C[StrView]) -> None:
    one: list[_] = [v]  # tpyc: type(/list\[str\]/)
    one_t: list[str] = [v]
    tp: tuple[_, int32] = (v, 1)  # tpyc: type(/tuple\[str, int32\]/)
    fld: list[_] = [obj.v]  # tpyc: type(/list\[str\]/)
    cm: list[_] = [x for x in vs]  # tpyc: type(/list\[str\]/)
    cm_t: list[str] = [x for x in vs]
    print("view literal positions:", one, one_t, tp, fld, cm, cm_t)


# A select between an existing view and a built one at a literal position
# owns either string, so the change to `xs` after the binding does not show.
def mixed_select(v: StrView, xs: list[str], c: bool) -> None:
    saved: list[_] = [v if c else xs[0].strip()]  # tpyc: type(/list\[str\]/)
    xs[0] = "new"
    print("view mixed select:", saved)


# The field of a `min` that may pick a temporary record owns its string
# at the literal position, as the unannotated `y` does (`min` picks the
# shorter, temporary one here).
def temporary_record(n: Named, p: str) -> None:
    x: list[_ | None] = [min(n, Named(p + "longer"), key=rank).val]  # tpyc: type(/list\[str \| None\]/)
    y = min(n, Named(p + "longer"), key=rank).val
    junk = [p * 50 for _ in range(10)]
    print("view temporary record:", x, y, len(junk))


# An empty `list()` arm supplies no element: the built arm's view owns.
def empty_arm(xs: list[str], flag: bool) -> None:
    data: list[_] = [xs[0].strip()] if flag else list()  # tpyc: type(/list\[str\]/)
    xs[0] = "new"
    print("view empty arm:", data)


# A `Send` / `Sync` marker wraps the part as it stands: the built view
# owns, as the spelled `Sync[str]` / `Send[str]` does.
def markers(xs: list[str]) -> None:
    sy: list[Sync[_] | None] = [xs[0].strip()]  # tpyc: type(/list\[str \| None\]/)
    sy_t: list[Sync[str] | None] = [xs[0].strip()]
    se: list[Send[_] | None] = [xs[0].strip()]  # tpyc: type(/list\[str \| None\]/)
    se_t: list[Send[str] | None] = [xs[0].strip()]
    xs[0] = "new"
    print("view markers:", sy, sy_t, se, se_t)


def main() -> None:
    whole(["  old  "], "kept")
    whole_selects("v", " p ", [" old "], False)
    whole_selects("v", " p ", [" old "], True)
    both_arms_built(["  a  ", " b "], True)
    copied_record([Named("long"), Named("a")], Named("b"), True,
                  [" ab ", " c "])
    field_reads("fv")
    lv: list[StrView] = []
    lv.append("lv")
    literal_positions("lp", lv, C[StrView]("fo"))
    mixed_select("kept", ["  old  "], True)
    mixed_select("kept", ["  old  "], False)
    temporary_record(Named("an existing value longer than the temporary"), "q")
    empty_arm(["  old  "], True)
    empty_arm(["  old  "], False)
    markers(["  old  "])
    elements(["  old  "])
    comprehensions(["  a  ", " b "])
    a = "a"
    vs: list[StrView] = []
    vs.append(a)
    existing(vs, ["b"])
    selected(vs, [], True)
    wrapped(vs, " p ")
    whole_values(vs, [], True, " p ")
    bytes_elements([b"abc"])
