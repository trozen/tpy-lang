"""Send/Sync diagnostic chain-walker (docs/SEND_SYNC_DESIGN.md OQ6).

`why_not_send` / `why_not_sync` explain *why* a type fails the Send / Sync
trait. They never re-derive the boolean answer -- `t.is_send()` / `t.is_sync()`
stay the single source of truth. The walker only attributes an already-False
answer to the sub-components that carry it (record fields and bases, container
type-args, union members, tuple elements, wrapper payloads, frame slots),
bottoming out in a per-form leaf reason. Adding a new Send/Sync-bearing TpyType
therefore needs one arm here, not a second copy of the rule.

The walk and the indented-tree renderer are shared with the movability and
nocopy diagnostics in `trait_chain`; this module supplies only the
Send/Sync-specific predicate, sub-component enumeration, and leaf reasons
(`send_chain_funcs`), and beside them those of the `Copyable` trait
(`copy_chain_funcs`), whose rule is `typesys.copy_parts`.
`render_chain` is re-exported (parameterized by the trait) for enforcement
sites, `assert_send[T]()` failures, and `--explain-send`.
"""
from typing import TYPE_CHECKING, Callable, Iterable, Iterator, Optional

from tpyc import qnames
from tpyc.typesys import (
    TpyType, NominalType, UnionType, TupleType, OptionalType, PtrType,
    OwnType, ReadonlyType, RefType, SendType, SyncType, FrameType,
    CallableType, TypeParamRef, AliasRef, RecursiveAliasInstanceType,
    RecordInfo, copy_parts, labeled_fields_and_parents_under_args,
)
from .trait_chain import ChainNode, Part, build_chain, render_chain as _render_chain

if TYPE_CHECKING:
    from .context import SemanticContext

# Back-compat alias: callers that referenced the chain node type by name.
SendChain = ChainNode


def send_chain_funcs(send: bool) -> tuple[
        Callable[[TpyType], bool], Callable[[TpyType], Iterator[Part]],
        Callable[[TpyType], str]]:
    """The (conforms, parts, leaf_reason) triple for `build_chain`, with the
    send/sync selector bound in."""
    return (
        (lambda t: t.is_send() if send else t.is_sync()),
        (lambda t: _parts(t, send)),
        (lambda t: _leaf_reason(t, send)),
    )


def why_not_send(t: TpyType) -> Optional[ChainNode]:
    """Return a derivation tree for why `t` is not Send, or None if it is."""
    return build_chain(t, str(t), *send_chain_funcs(True))


def why_not_sync(t: TpyType) -> Optional[ChainNode]:
    """Return a derivation tree for why `t` is not Sync, or None if it is."""
    return build_chain(t, str(t), *send_chain_funcs(False))


def copy_chain_funcs(ctx: 'SemanticContext',
                     declared_at: 'Callable[[RecordInfo], str | None] | None' = None,
                     ) -> tuple[Callable[[TpyType], bool],
                                Callable[[TpyType], Iterable[Part]],
                                Callable[[TpyType], str]]:
    """The (conforms, parts, leaf_reason) triple of the `Copyable` trait;
    `declared_at` as `SemanticContext.nocopy_leaf_reason` takes it."""
    return (
        (lambda t: not ctx.is_type_non_copyable(t)),
        (lambda t: copy_parts(t)[1]),
        (lambda t: ctx.nocopy_leaf_reason(t, declared_at)),
    )


def why_not_copyable(t: TpyType, ctx: 'SemanticContext') -> Optional[ChainNode]:
    """Return a derivation tree for why `t` is not Copyable, or None if it is."""
    return build_chain(t, str(t), *copy_chain_funcs(ctx))


def why_not_frame(frame: FrameType, label: str, send: bool) -> Optional[ChainNode]:
    """Derivation tree for a concrete value's captured-state `frame`, rooted
    at `label` (the value's static type). Used at Send[T] / Sync[T] conversion
    sites where the static type is an erased callable carrying no slots, but
    the lambda / function-ref value has a classified FrameType that names the
    offending capture. Returns None if the frame conforms; a childless chain
    means the cause is a sub-frame (not an own slot) the caller should ignore
    in favour of the static-type chain."""
    return build_chain(frame, label, *send_chain_funcs(send))


def render_chain(chain: ChainNode, send: bool) -> str:
    return _render_chain(chain, "Send" if send else "Sync")


# -- internals --

def _parts(t: TpyType, send: bool) -> Iterator[Part]:
    """The sub-components of `t` that can carry the failure, one level deep,
    mirroring the recursion in each type's `is_send` / `is_sync`. None ->
    `t` is a leaf whose own shape is the reason."""
    from tpyc.type_def_registry import type_def_of, resolve_send_sync

    if isinstance(t, NominalType):
        td = type_def_of(t)
        # Mirror NominalType.is_send/is_sync precedence: a TypeDef rule
        # (builtin qname behavior, e.g. list[T] Send-iff-T) wins over the
        # record-level answer. When the rule fires, the cause -- if any -- is
        # a non-conforming type-arg; otherwise the type is an inherent leaf
        # (mutable container, borrowed view).
        if td is not None:
            rule = td.is_send if send else td.is_sync
            if resolve_send_sync(rule, t.type_args) is not None:
                for arg in t.type_args:
                    if isinstance(arg, TpyType):
                        yield ("type_arg", arg), str(arg), arg
                return
        rec = td.record if td is not None else None
        if rec is None:
            return
        # @nosend / @nosync force the answer to False regardless of fields.
        override = rec.send_override if send else rec.sync_override
        if override is False:
            return
        # Conditional override (@unsafe_send/@unsafe_sync with if_params_*): reaching here
        # means the condition failed (the override only ever grants the trait),
        # so a type param lacks a required marker. Point at that param and the
        # marker it lacks, not at the internal fields the override abstracts over.
        when = rec.send_override_when if send else rec.sync_override_when
        if when is not None:
            outer_q = qnames.SEND if send else qnames.SYNC
            named = False
            for name, arg in zip(rec.type_params, t.type_args):
                if not isinstance(arg, TpyType):
                    continue
                label = f"type parameter '{name}' = {arg}"
                # When the arg fails the very trait being explained, walk it:
                # the sub-chain renders cleanly under this trait's renderer.
                if outer_q in when and not (arg.is_send() if send else arg.is_sync()):
                    yield ("type_param", name), label, arg
                    named = True
                    continue
                # Cross-trait: the arg satisfies the explained trait but lacks
                # the *other* marker the bound also requires. Name it, since the
                # single-trait renderer can't render that sub-chain correctly.
                for trait_q in when:
                    trait_send = (trait_q == qnames.SEND)
                    if (arg.is_send() if trait_send else arg.is_sync()):
                        continue
                    tname = "Send" if trait_send else "Sync"
                    yield ChainNode(
                        label, f"the bound also requires {tname}, which {arg} lacks", ())
                    named = True
                    break
            if named:
                return
        for f, ft in labeled_fields_and_parents_under_args(rec, t.type_args):
            if f is not None:
                yield ("field", f.name, ft), f"field '{f.name}: {ft}'", ft
            else:
                yield ("base", ft), f"base '{ft}'", ft
        return

    if isinstance(t, UnionType):
        for m in t.members:
            yield ("member", m), str(m), m
        return

    if isinstance(t, TupleType):
        for i, e in enumerate(t.element_types):
            yield ("element", i, e), f"element {i}: {e}", e
        return

    if isinstance(t, OptionalType):
        yield ("inner",), str(t.inner), t.inner
        return

    if isinstance(t, PtrType):
        # Ptr[readonly[T]] is Sync iff T is; the inner pointee is the cause.
        if not send and t.is_readonly:
            yield ("pointee",), str(t.inner_pointee), t.inner_pointee
        return

    if isinstance(t, FrameType):
        if t.unclassified:
            return
        for s in t.slots:
            if (s.send if send else s.sync):
                continue
            if s.type is not None and not (
                    s.type.is_send() if send else s.type.is_sync()):
                yield ("slot", s.name), f"captured '{s.name}: {s.type}'", s.type
                continue
            yield ChainNode(
                f"captured '{s.name}'",
                "borrow/reference capture aliases originating-thread memory",
            )
        return

    if isinstance(t, OwnType):
        # Own[T].is_send delegates to T, so the wrapped type is the cause; but
        # Own[T] is never Sync (single-owner move slot), independent of T -- an
        # inherent leaf, not a pass-through.
        if send:
            yield ("wrapped",), str(t.wrapped), t.wrapped
        return

    if isinstance(t, (ReadonlyType, RefType, SendType, SyncType)):
        yield ("wrapped",), str(t.wrapped), t.wrapped


def _leaf_reason(t: TpyType, send: bool) -> str:
    trait = "Send" if send else "Sync"
    if isinstance(t, OwnType) and not send:
        return "single-owner move slot, not shareable across threads"
    if isinstance(t, PtrType):
        return "raw pointer, no ownership guarantee"
    if isinstance(t, CallableType):
        return (f"erased callable may capture non-{trait} state -- "
                f"wrap with {trait}[Callable[...]]")
    if isinstance(t, FrameType) and t.unclassified:
        return "captures state the compiler cannot classify"
    if isinstance(t, TypeParamRef):
        return f"unresolved type parameter '{t.name}'"
    if isinstance(t, (AliasRef, RecursiveAliasInstanceType)):
        return f"recursive type, conservatively not {trait}"
    if isinstance(t, NominalType):
        from tpyc.type_def_registry import type_def_of
        td = type_def_of(t)
        rec = td.record if td is not None else None
        if rec is not None and (rec.send_override if send else rec.sync_override) is False:
            return f"marked @no{trait.lower()}"
    # Builtin NominalType leaf: distinguish a borrowed view (Sync-but-not-Send)
    # from mutable shared state using the trait booleans themselves -- no qname
    # hardcoding.
    if send and t.is_sync():
        return "non-owning view borrows originating-thread storage"
    if not send and t.is_send():
        return "mutable container, aliased cross-thread mutation is unsynchronized"
    return f"not {trait}"
