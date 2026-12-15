"""Where sema places a body's locals: the placement table.

One `PlacementTable` per analyzed body. Sema writes it during the body's
walk (`SemanticContext.record_branch_decls`, the scope-escape hoist), it is
sealed once `resolve_all` has settled the types it holds, and it is stored
per body (`SemanticAnalyzer.function_placements`). Lowering reads a body's
placement only through the table its prescan carries.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, AbstractSet, Mapping

from .identity_map import IdentityMap

if TYPE_CHECKING:
    from .parse.nodes import TpyForEach, TpyStmt
    from .typesys import TpyType


_NO_DECLS: 'Mapping[str, TpyType | None]' = MappingProxyType({})


class PlacementSealedError(RuntimeError):
    """A write to a table whose body's analysis is over."""


@dataclass(eq=False)
class PlacementTable:
    """A body's placement records; fields and snapshot rule in
    docs/ARCHITECTURE.md "Placement table".

    A snapshot (`__deepcopy__`) shares `ahead` / `arms` but gives
    `front_maps` a new list of the same dicts: a caller keeps extending a
    statement's one dict, while a rejected trial's registration for
    settlement rolls back (BUGS.md#losing-trial-tuple-loop-local-refused)."""
    ahead: IdentityMap = field(default_factory=IdentityMap)
    arms: IdentityMap = field(default_factory=IdentityMap)
    front_sites: dict[str, list['TpyStmt']] = field(default_factory=dict)
    front_maps: list[dict] = field(default_factory=list)
    entry_backed: set[str] = field(default_factory=set)
    sealed: bool = False

    def __deepcopy__(self, memo: dict) -> 'PlacementTable':
        # Per field as docs/ARCHITECTURE.md "Placement table" says.
        new = PlacementTable(
            ahead=self.ahead, arms=self.arms,
            front_sites={name: list(sites)
                         for name, sites in self.front_sites.items()},
            front_maps=list(self.front_maps),
            entry_backed=set(self.entry_backed), sealed=self.sealed)
        memo[id(self)] = new
        return new

    def record(self, stmt: 'TpyStmt', mapping: dict, *,
               per_arm: bool = False) -> dict:
        """Declare `mapping`'s locals in front of `stmt` (`per_arm`: in each
        arm of `stmt`); returns the statement's one dict, which an
        incremental caller goes on extending."""
        self._check_open()
        if not per_arm:
            for name in mapping:
                sites = self.front_sites.setdefault(name, [])
                if not sites or sites[-1] is not stmt:
                    sites.append(stmt)
        table = self.arms if per_arm else self.ahead
        existing = table.get(stmt)
        if existing is not None:
            existing.update(mapping)
            return existing
        table[stmt] = mapping
        self.front_maps.append(mapping)
        return mapping

    def back_at_entry(self, name: str) -> None:
        self._check_open()
        self.entry_backed.add(name)

    def seal(self) -> None:
        self.sealed = True

    def ahead_of(self, stmt: 'TpyStmt') -> 'Mapping[str, TpyType | None]':
        """The locals declared in front of `stmt`, empty when none."""
        return self.ahead.get(stmt) or _NO_DECLS

    def arm_decls(self, stmt: 'TpyStmt') -> 'Mapping[str, TpyType | None]':
        """The locals each arm of `stmt` declares itself, empty when none."""
        return self.arms.get(stmt) or _NO_DECLS

    @staticmethod
    def assigns(head: 'TpyForEach') -> bool:
        """Whether a `for` head assigns a local declared before the loop
        rather than declaring its variable. Kept on the head itself: an
        await-lifted copy of the loop carries it over."""
        return head.hoist_loop_var

    def front_names(self) -> 'Mapping[str, list[TpyStmt]]':
        """Per name declared in front of some statement, those statements."""
        return self.front_sites

    def sites_of(self, name: str) -> 'tuple[TpyStmt, ...] | list[TpyStmt]':
        return self.front_sites.get(name, ())

    def backs_at_entry(self, name: str) -> bool:
        """Whether the scope-escape check backs `name` by an entry slot."""
        return name in self.entry_backed

    def entry_backed_names(self) -> AbstractSet[str]:
        return frozenset(self.entry_backed)

    def _check_open(self) -> None:
        if self.sealed:
            raise PlacementSealedError(
                "placement record after the body's analysis ended")


# A body with no sema walk of its own (a constant initializer's or a
# default's synthetic carrier): it places nothing.
EMPTY_PLACEMENT = PlacementTable(sealed=True)
