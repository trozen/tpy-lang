"""`tpyc --explain-send T` / `--explain-sync T`: print the structural
Send/Sync derivation for a named type (docs/SEND_SYNC_DESIGN.md OQ6).
`tpyc --explain-fact` / `--dump-facts` / `--dump-facts-filter`: print the
compiler's fact log.

Resolves the type expression through the entry module's real TypeResolver --
so user records, imports, and generic forms (`list[Order]`, `Send[Pet]`)
resolve exactly as they would in an annotation -- then renders the
why-not chain via the shared walker.
"""
from __future__ import annotations

import fnmatch
import sys
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

from .compilation_context import activate_compiler
from .facts import (Fact, FactError, FactNotFinal, Publish, is_published,
                    recording_fallback_reads)
from .identity_map import IdentityMap
from .parse.nodes import TpyFunction, TpyModule
from .sema.send_chain import (why_not_send, why_not_sync, render_chain,
                              send_chain_funcs)
from .sema.trait_chain import (ChainNode, Part, build_chain,
                               render_chain as render_trait_chain)
from .typesys import FunctionInfo, ModuleInfo, NominalType, RecordInfo, TpyType

if TYPE_CHECKING:
    from .compiler import Compiler, CompiledModule
    from .sema.context import SemanticContext


def explain_send_sync(
    compiled_modules: list['CompiledModule'], compiler: 'Compiler',
    type_string: str, send: bool,
) -> int:
    """Resolve `type_string` and print its Send/Sync derivation. Returns an
    exit code."""
    trait = "Send" if send else "Sync"
    entry = next((m for m in compiled_modules if m.is_entry_point), None)
    if entry is None or entry.ast.resolver is None:
        print(f"--explain-{trait.lower()}: no entry module to resolve "
              f"'{type_string}' against", file=sys.stderr)
        return 1
    resolver = entry.ast.resolver
    try:
        ref = resolver.parse_type_ref(type_string)
    except SyntaxError as e:
        print(f"--explain-{trait.lower()}: cannot parse type '{type_string}': {e}",
              file=sys.stderr)
        return 1

    with activate_compiler(compiler):
        try:
            resolved = resolver.resolve(ref)
        except FactError:
            raise
        except Exception as e:  # resolver raises a variety of error classes
            print(f"--explain-{trait.lower()}: cannot resolve type "
                  f"'{type_string}': {e}", file=sys.stderr)
            return 1
        holds = resolved.is_send() if send else resolved.is_sync()
        if holds:
            print(f"{resolved} is {trait}")
            return 0
        chain = why_not_send(resolved) if send else why_not_sync(resolved)
        print(render_chain(chain, send) if chain is not None
              else f"{resolved} is not {trait}")
        return 0


def _display_qname(qname: str, entry: str) -> str:
    """The entry module's `__main__` prefix spelled by its file name; a
    module merely named like it (`__main__helper`) keeps its name."""
    if qname == "__main__" or qname.startswith("__main__."):
        return entry + qname[len("__main__"):]
    return qname


class DefNames:
    """How a def (`TpyFunction`, a fact subject of its own) is spelled: by
    its module, lexical owner (class, enclosing def) and name, as sema
    recorded it where the def's `body_yields` was published
    (`Compiler.def_names`). Defs sharing that spelling (a redefinition, an
    expansion's clones, overload copies, synthetic carriers) add
    `@<line>`, and `#<n>` in publication order when they share the line
    too. A def sema never decided is `?.<name>`."""

    def __init__(self, compiler: 'Compiler', entry: str) -> None:
        by_path: dict[str, list[TpyFunction]] = {}
        for func, (module, name) in compiler.def_names.items():
            by_path.setdefault(_display_qname(f"{module}.{name}", entry),
                               []).append(func)
        # def -> (module, spelling shared by its variants, its own spelling)
        self.names: IdentityMap[TpyFunction, tuple[str, str, str]] = IdentityMap()
        for func, (module, name) in compiler.def_names.items():
            path = _display_qname(f"{module}.{name}", entry)
            variants = by_path[path]
            own = path
            if len(variants) > 1:
                line = func.loc.line if func.loc is not None else "?"
                own = f"{path}@{line}"
                same_line = [v for v in variants
                             if (v.loc.line if v.loc is not None else "?") == line]
                if len(same_line) > 1:
                    own += f"#{next(i for i, v in enumerate(same_line, 1) if v is func)}"
            self.names[func] = (module, path, own)
        self.nested_def_of = compiler.nested_def_of
        # A parsed module (a fact subject of its own) names itself nowhere.
        self.modules: IdentityMap[TpyModule, str] = IdentityMap(
            (m.ast, name) for name, m in compiler.modules.items()
            if m.ast is not None)

    def module_of(self, func: TpyFunction) -> str | None:
        entry = self.names.get(func)
        return entry[0] if entry is not None else None

    def spelling(self, func: TpyFunction) -> str:
        entry = self.names.get(func)
        return entry[2] if entry is not None else f"?.{func.name}"

    def matches(self, func: TpyFunction, subject: str) -> bool:
        """`subject` names `func`: its own spelling, or the spelling all its
        variants share."""
        entry = self.names.get(func)
        return entry is not None and subject in (entry[1], entry[2])


def _def_of(obj: object, defs: 'DefNames | None') -> TpyFunction | None:
    """The def a fact subject is spelled by: a def itself, or the def
    behind a function whose def sema named -- one spelling for both owners
    of a def's facts."""
    if isinstance(obj, TpyFunction):
        return obj
    if not isinstance(obj, FunctionInfo) or defs is None:
        return None
    nested = defs.nested_def_of.get(obj)
    if nested is not None:
        return nested
    if obj.body is not None and defs.module_of(obj.body) is not None:
        return obj.body
    return None


def fact_subject(obj: object, entry: str,
                 defs: 'DefNames | None' = None) -> str:
    """How `--explain-fact` / `--dump-facts` spell a fact's subject: a record
    or a module by its qualified name, a function by its owner's and its own
    (the entry module by its file, `main.A`), a def -- or a function sema
    named its def -- as `DefNames` does."""
    func = _def_of(obj, defs)
    if func is not None:
        return defs.spelling(func) if defs is not None else f"?.{func.name}"
    if isinstance(obj, RecordInfo):
        return _display_qname(obj.qualified_name(), entry)
    if isinstance(obj, FunctionInfo):
        owner = obj.owning_type_qname
        if owner:
            return _display_qname(f"{owner}.{obj.name}", entry)
        if obj.qualified_name:
            return _display_qname(obj.qualified_name, entry)
        module = obj.originating_module or "?"
        return _display_qname(f"{module}.{obj.name}", entry)
    if isinstance(obj, ModuleInfo):
        return _display_qname(obj.name, entry)
    if isinstance(obj, TpyModule):
        name = defs.modules.get(obj) if defs is not None else None
        return _display_qname(name, entry) if name is not None else "?"
    return repr(obj)


def _subject_module(obj: object, defs: DefNames) -> str | None:
    """The module a fact's subject belongs to."""
    func = _def_of(obj, defs)
    if func is not None:
        return defs.module_of(func)
    if isinstance(obj, TpyModule):
        return defs.modules.get(obj)
    return (getattr(obj, "defining_module", None)
            or getattr(obj, "originating_module", None) or getattr(obj, "name", None))


def _module_of(compiler: 'Compiler', name: str | None) -> 'CompiledModule | None':
    if name == "__main__":
        return next((m for m in compiler.modules.values() if m.is_entry_point), None)
    return compiler.modules.get(name or "")


def _short_fact(name: str) -> str:
    return name.split(".", 1)[1]


def _publish_line(p: Publish, entry: str, defs: DefNames) -> str:
    value = p.value
    if isinstance(value, bool):
        value = "true" if value else "false"
    elif isinstance(value, str):
        value = f"'{value}'"
    elif isinstance(p.subject, TpyModule):
        value = f"{sum(map(len, value.values()))} entries"
    provider = p.fact.provider.removeprefix("tpyc.")
    return (f"{p.fact.name} {fact_subject(p.subject, entry, defs)} = {value}   "
            f"(published at {p.where} by {provider})")


def _declared_at(compiler: 'Compiler', record: RecordInfo) -> str | None:
    owner = _module_of(compiler, record.defining_module)
    if owner is None or owner.ast is None:
        return None
    for r in owner.ast.all_records():
        if r.name == record.name and r.loc is not None:
            return f"{owner.path.name}:{r.loc.line}"
    return None


def _published_chain(ctx: 'SemanticContext', typ: NominalType, fact: Fact,
                     conforms: Callable[[TpyType], bool],
                     parts: Callable[[TpyType], Iterable[Part]],
                     leaf: Callable[[TpyType], str],
                     inherent: Callable[[TpyType], bool] = lambda _t: False,
                     ) -> tuple[ChainNode | None, list[tuple[TpyType, Fact]]]:
    """Why `typ` fails `fact`'s trait, walked over published evidence only,
    and the records left out because a fact the walk read was never
    published (an import-cycle peer of a failed compile), each with that
    fact: `fact` itself, or the trait a conditional override asks of a type
    argument (`@unsafe_sync(if_params_send=True)` reads Send). A record part reads its own
    publication rather than a rule's fallback answer; a part built of other
    types (a tuple, a container) whose answer could not be read is walked
    part by part; such a part, or one whose answer rests on a left-out part,
    is left out itself when none of its parts carries a cause. A part left
    causeless by a cycle is kept only when `inherent` gives it a cause of its
    own."""
    unpublished: list[tuple[TpyType, Fact]] = []
    left_types: list[TpyType] = []
    unread: list[TpyType] = []
    dropped: list[TpyType] = []

    def left_out(t: TpyType, missing: Fact = fact) -> None:
        if t not in left_types:
            left_types.append(t)
        if (t, missing) not in unpublished:
            unpublished.append((t, missing))

    def not_read(t: TpyType, e: FactNotFinal) -> None:
        # The peer whose unpublished fact stopped the read is named too: it
        # may sit behind a type argument a rule asks about
        # (`@unsafe_send(if_params_send=True)`, a TypeDef container).
        unread.append(t)
        if e.fact is not None and isinstance(e.subject, RecordInfo):
            left_out(NominalType(e.subject.name,
                                 _module_qname=e.subject.qualified_name()),
                     e.fact)

    def fell_back(t: TpyType, reads: list[tuple[object, str]]) -> bool:
        # A rule answered a class's trait without its TypeDef (an
        # import-cycle peer still a skeleton): that answer is no evidence, so
        # the part that read it is left out and the peer's fact is named.
        missing = []
        for subject, trait in reads:
            peer = (ctx.registry.get_record_for_type(subject)
                    if isinstance(subject, NominalType) else None)
            peer_fact = RecordInfo.is_send if trait == "send" else RecordInfo.is_sync
            if peer is not None and not is_published(peer, peer_fact):
                missing.append((subject, peer_fact))
        if not missing:
            return False
        unread.append(t)
        for subject, peer_fact in missing:
            left_out(subject, peer_fact)
        return True

    def holds(t: TpyType) -> bool:
        record = (ctx.registry.get_record_for_type(t)
                  if isinstance(t, NominalType) else None)
        if record is not None and not is_published(record, fact):
            left_out(t)
            return True
        try:
            with recording_fallback_reads() as reads:
                answer = conforms(t)
        except FactNotFinal as e:
            not_read(t, e)
            return False
        return False if fell_back(t, reads) else answer

    def keep(t: TpyType, cyclic: bool) -> bool:
        # A cause of its own (a declared `@nocopy`) stands whatever its
        # parts could not be read.
        if inherent(t):
            return True
        if cyclic or t in unread or any(
                not isinstance(part, ChainNode)
                and (part[2] in left_types or part[2] in dropped)
                for part in read_parts(t)):
            dropped.append(t)
            return False
        return True

    def read_parts(t: TpyType) -> list[Part]:
        # A part list can itself ask a trait (a conditional `@unsafe_send`
        # over its type arguments, a frame's slots).
        try:
            with recording_fallback_reads() as reads:
                found = list(parts(t))
        except FactNotFinal as e:
            not_read(t, e)
            return []
        return [] if fell_back(t, reads) else found

    return build_chain(typ, str(typ), holds, read_parts, leaf, keep_leaf=keep), unpublished


def _record_chain(compiler: 'Compiler', p: Publish) -> list[str]:
    """The cause lines under a record-trait publish, rendered from the
    existing cause walks (`SemanticContext.nocopy_parts`, `send_chain`)."""
    record = p.subject
    typ = NominalType(record.name, _module_qname=record.qualified_name())
    ctx = _context_of(compiler, record.defining_module)
    if ctx is None:
        return []
    if p.fact is RecordInfo.is_nocopy and p.value:
        def leaf(t: TpyType) -> str:
            return ctx.nocopy_leaf_reason(t, lambda r: _declared_at(compiler, r))

        def declared(t: TpyType) -> bool:
            record = ctx.registry.get_record_for_type(t)
            return record is not None and record.declared_nocopy

        chain, unpublished = _published_chain(
            ctx, typ, RecordInfo.is_nocopy, lambda t: not ctx.is_type_nocopy(t),
            ctx.nocopy_parts, leaf, declared)
        text = render_trait_chain(chain, "copyable") if chain is not None else None
    elif p.fact in (RecordInfo.is_send, RecordInfo.is_sync) and not p.value:
        send = p.fact is RecordInfo.is_send
        chain, unpublished = _published_chain(ctx, typ, p.fact, *send_chain_funcs(send))
        text = render_chain(chain, send) if chain is not None else None
    else:
        return []
    lines = ["  " + line for line in text.splitlines()] if text else []
    return lines + [f"  (not walked: the {_short_fact(missing.name)} fact of "
                    f"'{t}' was never published)"
                    for t, missing in unpublished]


def _context_of(compiler: 'Compiler', name: str | None) -> 'SemanticContext | None':
    """The semantic context of module `name`, also for a module whose
    declarations stopped at an error (the fact log keeps every module's)."""
    module = _module_of(compiler, name)
    if module is None:
        return None
    if module.analyzer is not None:
        return module.analyzer.ctx
    log = compiler.facts.log
    return log.contexts.get(module.name) if log is not None else None


def explain_facts(compiler: 'Compiler', explain: str | None,
                  dump: str | None) -> int:
    """`--explain-fact SUBJECT.FACT`: the publish of one fact with its cause
    chain. `dump` "" (`--dump-facts`): every publish of the user's modules;
    a glob (`--dump-facts-filter GLOB`): every publish matching it over
    `SUBJECT.FACT` or the fact name; "seals": every seal in order. Reads the
    compile's fact log, so it works after a failed compile too. Returns an
    exit code."""
    log = compiler.facts.log
    if log is None:
        return 1
    entry = next((m.name for m in compiler.modules.values()
                  if m.is_entry_point), "__main__")
    if dump == "seals":
        for seal in log.seals:
            print(seal)
        return 0
    defs = DefNames(compiler, entry)
    if dump is not None:
        user = {name for name, m in compiler.modules.items()
                if compiler.is_user_module(m)} | {"__main__"}
        for p in log.publishes:
            key = f"{fact_subject(p.subject, entry, defs)}.{_short_fact(p.fact.name)}"
            if dump == "":
                if _subject_module(p.subject, defs) not in user:
                    continue
            elif not (fnmatch.fnmatchcase(key, dump)
                      or fnmatch.fnmatchcase(p.fact.name, dump)):
                continue
            print(_publish_line(p, entry, defs))
        return 0
    assert explain is not None
    subject, _, short = explain.rpartition(".")
    found = [p for p in log.publishes
             if _short_fact(p.fact.name) == short
             and (defs.matches(_def_of(p.subject, defs), subject)
                  if _def_of(p.subject, defs) is not None
                  else fact_subject(p.subject, entry, defs) == subject)]
    if not found:
        print(f"--explain-fact: no fact '{short}' was published for "
              f"'{subject}'", file=sys.stderr)
        return 1
    with activate_compiler(compiler):
        for p in found:
            print(_publish_line(p, entry, defs))
            if p.fact.owner is RecordInfo:
                for line in _record_chain(compiler, p):
                    print(line)
    return 0
