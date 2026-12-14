"""A frontend plugin for the case's `.itp` files: `counter.itp` lowers to
one IR record, `Counter`, an iterator over a `Ptr[Node]` cursor whose
`__next__` (no declared error return) steps twice, then ends with a bare
`raise StopIteration`; the entry `main.itp` runs `driver.main()`."""

from pathlib import Path

from tpyc.frontend_ir.nodes import (
    Assign, Attr, AugAssign, BinOpKind, Call, CmpOpKind, Compare, ExprStmt, Field,
    FromImport, FrontendModule, Function, If, ImportName, IntLit, Name,
    NamedType, Param, PointerType, Raise, Record, Return)
from tpyc.frontend_plugin import FrontendOutput, FrontendPlugin, WorkspaceContext


def _field(name: str) -> Attr:
    return Attr(target=Name(ident="self"), ident=name)


def _counter() -> Record:
    ptr = PointerType(inner=NamedType(name="Node"))
    init = Function(
        name="__init__", is_method=True,
        params=(Param(name="self"), Param(name="cur", type=ptr)),
        body=(Assign(targets=(_field("cur"),), value=Name(ident="cur")),
              Assign(targets=(_field("steps"),), value=IntLit(value=0))))
    it = Function(name="__iter__", is_method=True, params=(Param(name="self"),),
                  return_type=NamedType(name="Counter"),
                  body=(Return(value=Name(ident="self")),))
    step = Function(
        name="__next__", is_method=True, params=(Param(name="self"),),
        return_type=ptr,
        body=(If(cond=Compare(lhs=_field("steps"), ops=(CmpOpKind.GE,),
                              comparators=(IntLit(value=2),)),
                 then_body=(Raise(value=Name(ident="StopIteration")),)),
              AugAssign(target=_field("steps"), op=BinOpKind.ADD,
                        value=IntLit(value=1)),
              Return(value=_field("cur"))))
    return Record(
        name="Counter",
        fields=(Field(name="cur", type=ptr),
                Field(name="steps", type=NamedType(name="int32"))),
        methods=(init, it, step))


class ItpFrontend(FrontendPlugin):
    name = "itp"
    extensions = (".itp",)

    def parse(self, ctx: WorkspaceContext, module_name: str,
              file_path: Path) -> FrontendOutput:
        if file_path.stem == "main":
            return FrontendOutput(module=FrontendModule(
                qname=module_name, source_language="itp",
                imports=(FromImport(module="driver",
                                    names=(ImportName("main", "main"),)),),
                top_level_stmts=(ExprStmt(value=Call(callee=Name(ident="main"))),)))
        imports = (FromImport(module="tpy", names=(ImportName("int32", "int32"),)),
                   FromImport(module="item", names=(ImportName("Node", "Node"),)))
        return FrontendOutput(module=FrontendModule(
            qname=module_name, source_language="itp", imports=imports,
            records=(_counter(),)))


PLUGIN = ItpFrontend
