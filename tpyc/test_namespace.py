"""Namespace binding facts that a rebind of a name keeps."""

from tpyc.namespace import (BindingKind, ConstantDecl, ConstantKind,
                            NameBinding, Namespace)
from tpyc.parse.nodes import SourceLocation
from tpyc.typesys import INT32


def test_a_rebind_keeps_the_constant_declaration() -> None:
    # The statement walk rebinds a module Final the constants step bound;
    # a constant initializer reading it later still finds the declaration.
    ns = Namespace()
    decl = ConstantDecl(ConstantKind.FINAL, SourceLocation(line=2), runtime=True)
    ns.bind_variable("K", INT32, constant=decl)
    ns.bind_variable("K", INT32)
    found = ns.lookup_local("K")
    assert found is not None and found.constant is decl


def test_a_rebind_to_another_kind_drops_the_constant_declaration() -> None:
    ns = Namespace()
    ns.bind_variable("K", INT32, constant=ConstantDecl(
        ConstantKind.CLASS_VAR, None))
    ns.bind(NameBinding(kind=BindingKind.FUNCTION, name="K", func_infos=[]))
    found = ns.lookup_local("K")
    assert found is not None and found.constant is None
