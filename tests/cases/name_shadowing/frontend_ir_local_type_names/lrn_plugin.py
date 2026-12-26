"""A frontend plugin for the case's `.lrn` files: `shapes.lrn` lowers to
an IR module defining a record named like tpy's `Range`, a record with a
field of that type, a function constructing it, a module variable named
`int32` beside a function typed `int32`, a function using the builtin `list`
it does not define, an enum named `_`, and a function reading a module the
IR imports under another name; the entry `main.lrn` runs `driver.main()`."""

from pathlib import Path

from tpyc.frontend_ir.nodes import (
    Assign, Attr, Call, Enum, EnumValue, ExprStmt, Field, FromImport, FrontendModule,
    Function, Import, ImportName, IntLit, Name, NamedType, Param, Record, Return,
    TypeTypeArg, VarDecl)
from tpyc.frontend_plugin import FrontendOutput, FrontendPlugin, WorkspaceContext

_INT = NamedType(name="int32")


def _self(name: str) -> Attr:
    return Attr(target=Name(ident="self"), ident=name)


def _range() -> Record:
    init = Function(
        name="__init__", is_method=True, params=(Param(name="self"),),
        body=(Assign(targets=(_self("First"),), value=IntLit(value=0)),))
    return Record(name="Range", fields=(Field(name="First", type=_INT),),
                  methods=(init,))


def _holder() -> Record:
    # Field type `Range` names the module's record, not tpy's Range.
    init = Function(
        name="__init__", is_method=True, params=(Param(name="self"),),
        body=(Assign(targets=(_self("R"),), value=Call(callee=Name(ident="Range"))),))
    return Record(name="Holder", fields=(Field(name="R", type=NamedType(name="Range")),),
                  methods=(init,))


def _first() -> Function:
    # `lrng = Range()` constructs the module's record.
    lrng = Name(ident="lrng")
    return Function(
        name="first", return_type=_INT,
        body=(VarDecl(name="lrng", init=Call(callee=Name(ident="Range"))),
              Assign(targets=(Attr(target=lrng, ident="First"),), value=IntLit(value=3)),
              Return(value=Attr(target=lrng, ident="First"))))


def _builtin_list() -> Function:
    # Inverse: `list` is not defined here, so it is still the builtin.
    list_int = NamedType(name="list", args=(TypeTypeArg(value=_INT),))
    return Function(
        name="builtin_list", return_type=_INT,
        body=(VarDecl(name="xs", type=list_int, init=Call(callee=Name(ident="list"))),
              ExprStmt(value=Call(callee=Attr(target=Name(ident="xs"), ident="append"),
                                  args=(IntLit(value=7),))),
              Return(value=Call(callee=Name(ident="len"), args=(Name(ident="xs"),)))))


def _read_int32() -> Function:
    # A module variable named `int32` does not capture the type `int32`
    # (a frontend spells the types it synthesizes by name).
    return Function(name="read_int32", return_type=_INT,
                    body=(Return(value=Name(ident="int32")),))


def _pick() -> Function:
    # An enum named `_` is a type like any other, no `_` to infer in `list[_]`.
    enum = NamedType(name="_")
    xs = Name(ident="xs")
    return Function(
        name="pick", return_type=enum,
        body=(VarDecl(name="xs", type=NamedType(name="list", args=(TypeTypeArg(value=enum),)),
                      init=Call(callee=Name(ident="list"))),
              ExprStmt(value=Call(callee=Attr(target=xs, ident="append"),
                                  args=(Attr(target=Name(ident="_"), ident="Second"),))),
              Return(value=Call(callee=Attr(target=xs, ident="pop")))))


def _stock() -> Function:
    # `st` is what the IR's `Import` calls the module `store`.
    return Function(name="stock", return_type=_INT,
                    body=(Return(value=Attr(target=Name(ident="st"), ident="count")),))


class LrnFrontend(FrontendPlugin):
    name = "lrn"
    extensions = (".lrn",)

    def parse(self, ctx: WorkspaceContext, module_name: str,
              file_path: Path) -> FrontendOutput:
        if file_path.stem == "main":
            return FrontendOutput(module=FrontendModule(
                qname=module_name, source_language="lrn",
                imports=(FromImport(module="driver",
                                    names=(ImportName("main", "main"),)),),
                top_level_stmts=(ExprStmt(value=Call(callee=Name(ident="main"))),)))
        imports = (FromImport(module="tpy", names=(ImportName("int32", "int32"),)),
                   Import(module="store", alias="st"))
        return FrontendOutput(module=FrontendModule(
            qname=module_name, source_language="lrn", imports=imports,
            records=(_range(), _holder()),
            enums=(Enum(name="_", values=(EnumValue(name="First"), EnumValue(name="Second"))),),
            functions=(_first(), _builtin_list(), _read_int32(), _pick(),
                       _stock()),
            top_level_stmts=(VarDecl(name="int32", type=_INT, init=IntLit(value=5)),)))


PLUGIN = LrnFrontend
