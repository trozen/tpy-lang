"""Generic why-not-<trait> chain walker, shared by the trait diagnostics.

The trait-specific parts are supplied by the caller: a `conforms` predicate
(the trait's single source of truth -- the walker never re-derives it), a
`parts` function that enumerates a type's sub-components one level deep, and
a `leaf_reason` for a type whose own shape is the cause. This module owns the
parts that are identical across traits: the walk (conforming sub-trees
pruned, a back edge assumed conforming so self-referential types terminate,
no recursion, a type reached twice walked once) and the indented-tree
renderer.
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional, Union

from tpyc.typesys import TpyType


@dataclass(frozen=True)
class ChainNode:
    """One node of a why-not-<trait> derivation tree. `reason` is set only on
    leaves (the type whose own shape disqualifies it); interior nodes carry the
    failure down through `children`."""
    label: str
    reason: Optional[str] = None
    children: tuple["ChainNode", ...] = field(default_factory=tuple)
    # What the node is to its parent (a `parts` key): ("field", name, type),
    # ("type_arg", arg), ("base", base), ...; None where the walk has none.
    key: Optional[tuple] = field(default=None, compare=False)


# One level of a type's sub-components: (key, label, sub_type) each, or a
# ready leaf node for a cause that is not a type (a captured borrow).
Part = Union[tuple[Optional[tuple], str, TpyType], ChainNode]
Parts = Callable[[TpyType], Iterable[Part]]


def build_chain(
    t: TpyType,
    label: str,
    conforms: Callable[[TpyType], bool],
    parts: Parts,
    leaf_reason: Callable[[TpyType], str],
    keep_leaf: Callable[[TpyType, bool], bool] = lambda _t, cyclic: not cyclic,
) -> Optional[ChainNode]:
    """Derivation tree for why `t` fails the trait, or None if it conforms.
    Built with an explicit stack, so a chain as deep as a program's records
    needs no recursion: a type reached twice is walked once (both nodes share
    its children tuple, which `render_chain` prints once), and a back edge to
    a type still being walked is dropped. A sub-component that ends with no
    cause below it is a leaf when `keep_leaf(type, cyclic)` holds, else left
    out; `cyclic` says a back edge was dropped from it, and by default such a
    part is left out -- its failure is the cycle's, explained above it."""
    if conforms(t):
        return None
    done: dict[Any, Optional[tuple[Optional[str], tuple[ChainNode, ...]]]] = {}
    open_types = {t}
    # Each frame: the type, its remaining parts, the children built so far,
    # the (key, label) of the part being descended into, and whether a part
    # was a back edge.
    stack: list[list[Any]] = [[t, iter(parts(t)), [], None, False]]

    def attach(frame: list[Any], key, sub_label: str, sub) -> None:
        entry = done[sub]
        if entry is not None:
            frame[2].append(ChainNode(sub_label, entry[0], entry[1], key))
        else:
            # A part left out for a cycle leaves its holder's failure resting
            # on that cycle too.
            frame[4] = True

    while stack:
        frame = stack[-1]
        typ, remaining, kids = frame[0], frame[1], frame[2]
        descended = False
        for part in remaining:
            if isinstance(part, ChainNode):
                kids.append(part)
                continue
            key, sub_label, sub = part
            if sub in open_types:
                frame[4] = frame[4] or not conforms(sub)
                continue
            if conforms(sub):
                continue
            if sub in done:
                attach(frame, key, sub_label, sub)
                continue
            frame[3] = (key, sub_label)
            open_types.add(sub)
            stack.append([sub, iter(parts(sub)), [], None, False])
            descended = True
            break
        if descended:
            continue
        children = tuple(kids)
        if children:
            done[typ] = (None, children)
        elif typ is t or keep_leaf(typ, frame[4]):
            done[typ] = (leaf_reason(typ), ())
        else:
            done[typ] = None
        open_types.discard(typ)
        stack.pop()
        if stack:
            key, sub_label = stack[-1][3]
            attach(stack[-1], key, sub_label, typ)
    entry = done[t]
    assert entry is not None
    return ChainNode(label, entry[0], entry[1])


def render_chain(node: ChainNode, trait_name: str) -> str:
    """Render a derivation tree as an indented tree, e.g.

        list[Order] is not Send
        +-- field 'handler: Ptr[Buf]' is not Send (raw pointer)

    A subtree two nodes share (`build_chain`) is printed under the
    first; the later node says "(shown above)"."""
    lines: list[str] = []
    shown: set[int] = set()
    stack: list[tuple[ChainNode, str, bool]] = [(node, "", True)]
    while stack:
        n, prefix, is_root = stack.pop()
        if is_root:
            text = f"{n.label} is not {trait_name}"
            if not n.children and n.reason:
                text += f" ({n.reason})"
            lines.append(text)
            child_prefix = ""
        else:
            text = n.label
            if not n.children:
                text += f" is not {trait_name}"
                if n.reason:
                    text += f" ({n.reason})"
            elif id(n.children) in shown:
                text += " (shown above)"
            lines.append(f"{prefix}+-- {text}")
            child_prefix = prefix + "    "
            if n.children and id(n.children) in shown:
                continue
        if n.children:
            shown.add(id(n.children))
        for c in reversed(n.children):
            stack.append((c, child_prefix, False))
    return "\n".join(lines)
