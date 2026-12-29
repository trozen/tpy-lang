"""
TurboPython Namespace System

Unified name resolution for all binding types:
- Variables (local and global)
- User-defined functions
- User-defined records (classes)
- Imported modules
- Imported names (from X import Y)
- Builtins (__name__, etc.)

The namespace forms a chain: local_ns -> global_ns -> builtins_ns
Lookup traverses the chain, so inner bindings automatically shadow outer ones.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional, TYPE_CHECKING

from .facts import Kind, Seal, fact

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from .parse.nodes import SourceLocation
    from .typesys import TpyType, FunctionInfo, RecordInfo, NominalType


class ConstantKind(Enum):
    """What a class body or module declares a constant as."""
    FINAL = auto()       # `Final`: a compile-time constant
    CLASS_VAR = auto()   # `ClassVar`: a mutable static of its class
    # A `Final` bound to a C/C++ global (`native_global`): its value is
    # known only when the program runs, so no initializer reads it.
    NATIVE = auto()


@dataclass(frozen=True)
class ConstantDecl:
    """A constant declaration a binding names (`NameBinding.constant`):
    its kind, where it is declared (None for a compiler-made one, which
    precedes every statement), and whether a `Final`'s value is computed at
    program start rather than as a C++ constant expression."""
    kind: ConstantKind
    loc: 'SourceLocation | None'
    runtime: bool = False

    @fact(Seal.SIGNATURES, Kind.DERIVED)
    def folded_value(self) -> 'object':  # type: ignore[empty-body]
        """A compile-time `Final`'s folded value, landed in its declared
        type (int, float, bool, str, bytes or None), which a default
        narrowing it or constructing a number from it reads through the
        binding its read resolves to. Published by the constants step for a
        constant that folds to one, also one computed at program start."""


class BodyBinding(Enum):
    """What a class body binds a name to before a read written in it (a
    parameter default's, a class constant's initializer): the class-body
    classifier's answer (`registration.default_scope_name`)."""
    TYPE = "nested class"
    FINAL_CONSTANT = "Final class constant"
    CONSTANT = "class variable"
    METHOD = "method"
    FIELD = "field"


def body_binding_note(name: str, body: 'BodyBinding | None', *, before: str,
                      suggest_final: bool = False) -> str:
    """The rejection's pointer at the class-body binding `body` of `name`
    a read written before `before` (`the default`) reads, which a reader
    would otherwise take for the module's binding of that name."""
    if body is None:
        return ""
    note = (f"; the class body binds '{name}' to a {body.value} "
            f"before {before}")
    if suggest_final and body in (BodyBinding.FIELD, BodyBinding.CONSTANT):
        note += f" (declare it '{name}: Final = ...' to make it a constant)"
    return note


class BindingKind(Enum):
    """The kind of name binding."""
    VARIABLE = auto()       # Local or global variable
    FUNCTION = auto()       # User-defined function
    RECORD = auto()         # User-defined record (class)
    ENUM = auto()           # User-defined enum type
    MODULE = auto()         # import X
    IMPORTED_NAME = auto()  # from X import Y
    BUILTIN = auto()        # Built-in names like __name__
    TYPE_PARAM = auto()     # A class's or function's type parameter (`type`: its TypeParamRef)


@dataclass
class NameBinding:
    """A binding of a name to some entity."""
    kind: BindingKind
    name: str
    type: Optional[TpyType] = None           # For VARIABLE/BUILTIN
    func_infos: Optional[list[FunctionInfo]] = None  # For FUNCTION (single or @overload group)
    record_info: Optional[RecordInfo] = None  # For RECORD
    enum_type: Optional[NominalType] = None   # For ENUM (NominalType with TypeDef.enum)
    import_source: Optional[tuple[str, str]] = None  # For IMPORTED_NAME / an imported VARIABLE: (module, original_name)
    # RECORD only: sema introduced this binding under a name that is not the
    # record's own and has no C++ spelling of its own (`cls` in a
    # @classmethod), so consumers must spell the record, never the binding.
    is_sema_alias: bool = False
    # Registered for name resolution only, so frame collection skips it. Set
    # where the enclosing construct provides the resumable-frame storage
    # itself: a `with` item slot, or match's per-arm state. That coverage is
    # narrower than the constructs are -- a target the construct does not
    # cover has no slot at all today (see BUGS.md) -- so this flag preserves
    # the pre-existing frame layout rather than asserting one.
    frame_exempt: bool = False
    # VARIABLE only: a module global with namespace-scope storage
    # (`SemanticContext.define_module_global`), which other bodies read
    # later -- a name the module's statements bind only inside a block is
    # a local of `__tpy_init` instead. Kept across a rebind of the name.
    module_slot: bool = False
    # VARIABLE only: the module `Final` or class constant the binding is,
    # which a constant initializer may read (`ConstantReads`). Kept across
    # a rebind of the name, as `module_slot` is.
    constant: Optional[ConstantDecl] = None
    # A class body's own binding of the name (a class constant
    # initializer's namespace): what the body binds it to.
    class_body: Optional[BodyBinding] = None


@dataclass(frozen=True, eq=False)
class Blocked:
    """What a lookup finds for a name local to a function (its
    `local_names`, the `barrier` of the function's root namespace and
    scope) that no binding of the function reaches yet: the name is the
    function's local, so no outer binding of it -- an enclosing
    function's, the module's, a builtin -- answers the lookup. `root` is
    the namespace or scope whose barrier stopped it; `shadowed` is what
    the walk would have found past it, and `shadowed_owner` the namespace
    level holding that (both None for a scope's lookup, or when nothing
    outer binds the name)."""
    name: str
    root: object
    barrier: 'Mapping[str, SourceLocation | None]'
    shadowed: 'NameBinding | Blocked | None' = None
    shadowed_owner: 'Namespace | None' = None

    @property
    def first_bind_loc(self) -> 'SourceLocation | None':
        """Where the function first binds the name."""
        return self.barrier.get(self.name)


class Namespace:
    """A namespace containing name bindings with optional parent chain.

    Namespaces form a chain for nested scopes:
    - builtins_ns (root, no parent)
    - global_ns (parent=builtins_ns)
    - local_ns (parent=global_ns, per function/method)

    Lookup traverses the chain from inner to outer, so inner bindings
    automatically shadow outer ones.
    """

    def __init__(self, parent: Optional[Namespace] = None, *,
                 class_body: bool = False,
                 type_params_of: object = None):
        self.parent = parent
        self._bindings: dict[str, NameBinding] = {}
        # The names of the module that end up its submodules. Not written over
        # `_bindings`: a definition of the name finds itself there by identity.
        self.submodules: dict[str, NameBinding] = {}
        # A function root's local names (`Blocked`): a lookup of one that
        # this level does not bind stops here instead of reaching the parent.
        self.barrier: 'Mapping[str, SourceLocation | None] | None' = None
        self.class_body = class_body
        # The class or function declaration whose type parameters this
        # level binds.
        self.type_params_of = type_params_of

    def nested_parent(self) -> Namespace:
        """The level a nested scope written here (a comprehension, a
        lambda) encloses: Python's class scope does not enclose one, so
        a class body's is its parent's."""
        return (self.parent if self.class_body and self.parent is not None
                else self)

    def bind(self, binding: NameBinding) -> None:
        """Add a binding to this namespace."""
        prior = self._bindings.get(binding.name)
        if prior is not None and binding.kind == BindingKind.VARIABLE:
            if prior.module_slot:
                binding.module_slot = True
            if binding.constant is None:
                binding.constant = prior.constant
        self._bindings[binding.name] = binding

    def bind_variable(self, name: str, typ: TpyType, *,
                      constant: ConstantDecl | None = None,
                      import_source: tuple[str, str] | None = None) -> None:
        """Convenience method to bind a variable: a constant declaration
        (`constant`), or one imported from `import_source` (module,
        original name)."""
        self.bind(NameBinding(kind=BindingKind.VARIABLE, name=name, type=typ,
                              constant=constant, import_source=import_source))

    def bind_capture(self, name: str, typ: TpyType, *,
                     frame_exempt: bool) -> None:
        """Bind an `as`-capture (except / with / match target) as a variable.

        Never downgrades frame residency: when the name is already a
        frame-resident local, its assignments write to that slot, so a capture
        reusing the name must not strip it.
        """
        prior = self._bindings.get(name)
        if (prior is not None and prior.kind == BindingKind.VARIABLE
                and not prior.frame_exempt):
            frame_exempt = False
        self.bind(NameBinding(kind=BindingKind.VARIABLE, name=name, type=typ,
                              frame_exempt=frame_exempt))

    def bind_function(self, info: FunctionInfo) -> None:
        """Convenience method to bind a single user-defined function."""
        self.bind(NameBinding(kind=BindingKind.FUNCTION, name=info.name, func_infos=[info]))

    def bind_record(self, info: RecordInfo) -> None:
        """Convenience method to bind a user-defined record."""
        self.bind(NameBinding(kind=BindingKind.RECORD, name=info.name, record_info=info))

    def bind_enum(self, enum_type: NominalType, name: str | None = None) -> None:
        """Convenience method to bind a user-defined enum."""
        self.bind(NameBinding(kind=BindingKind.ENUM, name=name or enum_type.name, enum_type=enum_type))

    def bind_module(self, module_name: str, alias: str | None = None) -> None:
        """Convenience method to bind an imported module.

        Args:
            module_name: The canonical module name (e.g., "mypackage.utils").
            alias: Optional local name (e.g., "utils"). If None, uses
                   module_name as the local name.
        """
        local_name = alias if alias else module_name
        self.bind(NameBinding(
            kind=BindingKind.MODULE,
            name=local_name,
            import_source=(module_name, local_name) if local_name != module_name else None
        ))

    def bind_imported_name(self, name: str, module: str, original_name: str) -> None:
        """Convenience method to bind an imported name (from X import Y)."""
        self.bind(NameBinding(
            kind=BindingKind.IMPORTED_NAME,
            name=name,
            import_source=(module, original_name)
        ))

    def bind_builtin(self, name: str, typ: TpyType) -> None:
        """Convenience method to bind a builtin name."""
        self.bind(NameBinding(kind=BindingKind.BUILTIN, name=name, type=typ))

    def unbind(self, name: str) -> None:
        """Remove a binding from this namespace, if present.

        Only the local level -- an outer binding of the same name becomes
        visible again, which is what a scoped capture (`except ... as`)
        going out of scope means.
        """
        self._bindings.pop(name, None)

    def type_param_levels(self) -> 'Iterator[Namespace]':
        """The levels from this one out that bind type parameters."""
        ns: Namespace | None = self
        while ns is not None:
            if ns.type_params_of is not None:
                yield ns
            ns = ns.parent

    def has_local(self, name: str) -> bool:
        """True when THIS level binds `name`, parents excluded."""
        return name in self._bindings

    def lookup(self, name: str) -> 'NameBinding | Blocked | None':
        """Look up a name in this namespace and its parents.

        Returns the binding if found, `Blocked` when a function root's
        barrier stops the walk, None otherwise.
        Inner bindings automatically shadow outer ones.
        """
        return self.lookup_owned(name)[0]

    def lookup_owned(self, name: str
                     ) -> 'tuple[NameBinding | Blocked | None, Namespace | None]':
        """`lookup`, with the namespace level that answered it: the one
        binding the name, or the root whose barrier stopped the walk."""
        if name in self.submodules:
            return self.submodules[name], self
        if name in self._bindings:
            return self._bindings[name], self
        if self.barrier is not None and name in self.barrier:
            shadowed, owner = (self.parent.lookup_owned(name)
                               if self.parent else (None, None))
            return Blocked(name, self, self.barrier, shadowed, owner), self
        if self.parent:
            return self.parent.lookup_owned(name)
        return None, None

    def own_variables(self) -> dict[str, TpyType]:
        """The VARIABLE bindings of this level only, without parents."""
        return {name: b.type for name, b in self._bindings.items()
                if b.kind == BindingKind.VARIABLE and b.type is not None}

    def lookup_local(self, name: str) -> Optional[NameBinding]:
        """Look up a name only in this namespace (not parents).

        Useful for checking if a name is defined in the current scope
        without traversing the chain.
        """
        return self._bindings.get(name)

    def update_variable_type(self, name: str, typ: TpyType) -> bool:
        """Update the type of an existing variable binding.

        Returns True if the binding was found and updated, False otherwise.
        Only searches the local namespace (not parents).
        """
        binding = self._bindings.get(name)
        if binding and binding.kind == BindingKind.VARIABLE:
            binding.type = typ
            return True
        return False

    def update_variable_type_recursive(self, name: str, typ: TpyType) -> bool:
        """Update an existing variable binding at the level where it lives.

        Walks up the parent chain; rewrites the first VARIABLE binding found
        and returns True. Returns False if the name is not bound or the
        binding is non-variable.
        """
        ns: Optional[Namespace] = self
        while ns is not None:
            binding = ns._bindings.get(name)
            if binding is not None:
                if binding.kind == BindingKind.VARIABLE:
                    binding.type = typ
                    return True
                return False
            if ns.barrier is not None and name in ns.barrier:
                return False
            ns = ns.parent
        return False

    def all_bindings(self) -> dict[str, NameBinding]:
        """Return all bindings in this namespace (not including parents)."""
        return dict(self._bindings)

    def __contains__(self, name: str) -> bool:
        """Check if a name is bound in this namespace (not including parents)."""
        return name in self._bindings

    def __repr__(self) -> str:
        names = list(self._bindings.keys())
        parent_str = f" -> {repr(self.parent)}" if self.parent else ""
        return f"Namespace({names}{parent_str})"
