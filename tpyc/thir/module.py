"""A module's whole lowered output (`LoweredModule`): every body and
initializer THIR built for it before any of its C++ is printed.

Lowering (`CodeGenerator.lower_module`) fills it and seals it; printing
(`CodeGenerator.print_module`) and MIR only read it. A store after the
seal is an internal error: the printer never lowers.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Iterable, Iterator, Mapping

from ..compilation_context import rendering
from ..identity_map import IdentityMap
from ..typesys import qualify_shadowed_nominals

if TYPE_CHECKING:
    from ..parse import TpyFunction
    from ..typesys import ModuleRenderEnvs, RenderEnv, TpyType
    from .nodes import THIRExpr, THIRFunction


@dataclass(frozen=True)
class BodyNaming:
    """How one body names the types it spells: the render env and the
    shadow rule it is lowered under. A closure's signature is printed under
    its body's: the body's own names (a parameter, a comprehension
    variable) may hide an alias or a class that the code around the body
    spells."""
    env: 'RenderEnv'
    shadows: bool

    @contextmanager
    def scope(self) -> 'Iterator[None]':
        with rendering(self.env), qualify_shadowed_nominals(self.shadows, inherit=False):
            yield


class LoweredModuleSealed(RuntimeError):
    """A store into a `LoweredModule` after its lowering finished."""


class _SealedMap(IdentityMap):
    """An identity map that refuses stores once its module is sealed."""

    def __init__(self, owner: 'LoweredModule') -> None:
        super().__init__()
        self._owner = owner

    def _check(self) -> None:
        if self._owner.sealed:
            raise LoweredModuleSealed(
                f"internal error: a store into the lowered module "
                f"'{self._owner.module_name}' after its lowering finished")

    def __setitem__(self, key: object, value: Any) -> None:
        self._check()
        super().__setitem__(key, value)

    def __delitem__(self, key: object) -> None:
        self._check()
        super().__delitem__(key)

    def setdefault(self, key: object, default: Any) -> Any:
        self._check()
        return super().setdefault(key, default)

    def pop(self, key: object, *default: Any) -> Any:
        self._check()
        return super().pop(key, *default)

    def clear(self) -> None:
        self._check()
        super().clear()

    def update(self, source: Any) -> None:
        self._check()
        super().update(source)

    def __deepcopy__(self, memo: dict) -> 'IdentityMap':
        # A copied compiler state carries plain maps; the seal is the
        # pipeline's, not the data's.
        return IdentityMap(self).__deepcopy__(memo)


@dataclass(frozen=True)
class LoweredConstant:
    """A constant initializer or a default, lowered: its THIR expression and
    the C++ spelling of each module constant it reads by name (read-only,
    as everything the printer reads off a sealed module is: build one with
    `lowered_constant`)."""
    expr: 'THIRExpr'
    name_cpp: Mapping[str, str]


def lowered_constant(expr: 'THIRExpr',
                     name_cpp: Mapping[str, str]) -> LoweredConstant:
    """A `LoweredConstant` over a read-only copy of `name_cpp`."""
    return LoweredConstant(expr, MappingProxyType(dict(name_cpp)))


@dataclass(frozen=True)
class GlobalsPlan:
    """The module's global slots, as the generator classifies them before
    anything is printed: the declarations each kind of slot prints from, the
    type of every slot, the `Final` ones (namespace-scope constants) and the
    ones held through a pointer."""
    global_decls: list = field(default_factory=list)
    final_decls: list = field(default_factory=list)
    native_globals: list = field(default_factory=list)
    seen_globals: 'dict[str, TpyType | None]' = field(default_factory=dict)
    native_funcs: list = field(default_factory=list)


@dataclass(frozen=True)
class ModuleInputs:
    """What the driver tells a module's lowering about the program around
    it, kept for its printing: the module's tree, whether it is the entry
    point, its `<mod>_inl.hpp` (whether it emits one and the ones its .cpp
    includes), the import cycles, and the modules it may consult."""
    module: Any
    is_entry_point: bool
    emits_inl: bool
    inl_modules: tuple[str, ...]
    module_cycles: Mapping[str, frozenset[str]]
    user_module_imports: Any
    all_user_modules: Any
    implicit_stdlib_modules: Any


@dataclass
class LoweringStats:
    """What a module's lowering counted: the routed plain bodies (functions
    and constructors)."""
    routed_bodies: int = 0


class LoweredModule:
    """Every body and initializer of one module, lowered under that
    module's render envs, before any of its C++ is printed.

    The maps keep the names the printer and MIR read them by
    (`thir_functions`, `thir_constructors`, ...), each keyed by its source
    node's identity."""

    def __init__(self, module_name: str,
                 render_envs: 'ModuleRenderEnvs') -> None:
        self.module_name = module_name
        self.render_envs = render_envs
        self.sealed = False
        self.thir_functions: IdentityMap = _SealedMap(self)
        self.thir_constructors: IdentityMap = _SealedMap(self)
        self.thir_inherited_constructors: IdentityMap = _SealedMap(self)
        self.thir_resumable_frames: IdentityMap = _SealedMap(self)
        # None for a frame whose leaves were refused (a survey keeps going).
        self.thir_resumables: IdentityMap = _SealedMap(self)
        self._thir_top_level: 'THIRFunction | None' = None
        # How each body was lowered naming types, by its function; by None for
        # the module init.
        self.body_namings: 'IdentityMap[TpyFunction | None, BodyNaming]' = _SealedMap(self)
        self.final_inits: IdentityMap = _SealedMap(self)
        self.class_constants: IdentityMap = _SealedMap(self)
        # A default's lowered value per site it prints at
        # (`DefaultSite` -> `LoweredDefault`), by its landing.
        self.defaults: IdentityMap = _SealedMap(self)
        # Every header frame in the order its struct prints (the embedding
        # sort): (function, owning record, async).
        self.resumable_order: 'tuple[tuple[TpyFunction, str | None, bool], ...]' = ()
        self.same_module_generators: 'dict[tuple[str, str | None], TpyFunction]' = {}
        self.inputs: 'ModuleInputs | None' = None
        self.final_globals: frozenset[str] = frozenset()
        self.global_names: frozenset[str] = frozenset()
        self.pointer_globals: frozenset[str] = frozenset()
        self.native_global_names: dict[str, str] = {}
        self.globals_plan = GlobalsPlan()
        self.stats = LoweringStats()
        # Every placeholder whose default construction runs an `__init__`
        # with effects (`storage_write.PlaceholderRun`), and every slot
        # write or placeholder an instantiation decides
        # (`storage_write.OpenSlotMove` / `OpenPlaceholder`), with the
        # function whose body holds it.
        self.placeholder_runs: list = []
        self.open_obligations: list = []
        # A native module is declaration-only: nothing past its plain
        # bodies lowers (its init is the driver's, not a lowered body).
        self.native = False

    @property
    def thir_top_level(self) -> 'THIRFunction | None':
        """The `__tpy_init` body, lowered from the module's top-level
        statements."""
        return self._thir_top_level

    @thir_top_level.setter
    def thir_top_level(self, value: 'THIRFunction | None') -> None:
        if self.sealed:
            raise LoweredModuleSealed(
                f"internal error: a store into the lowered module "
                f"'{self.module_name}' after its lowering finished")
        self._thir_top_level = value

    def __setattr__(self, name: str, value: Any) -> None:
        if getattr(self, "sealed", False):
            raise LoweredModuleSealed(
                f"internal error: a store into the lowered module "
                f"'{self.module_name}' after its lowering finished")
        super().__setattr__(name, value)

    def seal(self) -> None:
        """End the lowering: every later store is an internal error, and
        every printer input is read-only."""
        for landing in list(self.defaults):
            self.defaults[landing] = MappingProxyType(dict(self.defaults[landing]))
        self.resumable_order = tuple(self.resumable_order)
        self.placeholder_runs = tuple(self.placeholder_runs)
        self.open_obligations = tuple(self.open_obligations)
        self.same_module_generators = MappingProxyType(
            dict(self.same_module_generators))
        self.native_global_names = MappingProxyType(dict(self.native_global_names))
        plan = self.globals_plan
        self.globals_plan = GlobalsPlan(
            tuple(plan.global_decls), tuple(plan.final_decls),
            tuple(plan.native_globals), MappingProxyType(dict(plan.seen_globals)),
            tuple(plan.native_funcs))
        self.sealed = True

    def store_default(self, landing: object, site: object,
                      lowered: Any) -> None:
        """Store `landing`'s default lowered for its use at `site`."""
        uses = self.defaults.get(landing)
        if uses is None:
            uses = {}
            self.defaults[landing] = uses
        elif self.sealed:
            self.defaults[landing] = uses  # raises
        uses[site] = lowered

    def default(self, landing: object, site: object) -> Any:
        """`landing`'s default lowered for its use at `site`; None for a
        use lowering did not enumerate."""
        uses = self.defaults.get(landing)
        return uses.get(site) if uses is not None else None

    def bodies(self) -> 'Iterable[object]':
        """Every lowered THIR body (functions, constructors, frame leaves,
        module init)."""
        yield from self.thir_functions.values()
        yield from self.thir_constructors.values()
        yield from (rb for rb in self.thir_resumables.values() if rb is not None)
        if self._thir_top_level is not None:
            yield self._thir_top_level
