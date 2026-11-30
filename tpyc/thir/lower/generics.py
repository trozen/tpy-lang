"""Type-arg spelling helpers for the generics frontier.

The invariant: every type spelled at a use site goes through one of these
renderers -- `typesys.expand_type_placeholders` (`type_arg_cpp` at
the placeholder's position: a function's own `{T}` the FUNCTION form, a
class's the CLASS form) for `{T}` template placeholders, raw `to_cpp()` for
`{cpp}`, and the resolver-bound `lc.render_type` where the type needs the
`TypeResolver`. A shape
whose spelling would need a transformation these do not apply
(representational-subst adapters, literal-mangled overloads) is not
lowered.

`expand_fi_template` itself lives in typesys (one substitution rule shared
across call sites); this module is the THIR-side import point.
"""

from __future__ import annotations

from ...typesys import expand_fi_template

__all__ = ["expand_fi_template"]
