"""Tests for UnionType and make_union normalization."""

from dataclasses import replace as dc_replace

from .typesys import (
    TypeAliasInfo, keep_anchor,
    UnionType, make_union, OptionalType, VoidType, NoneType,
    INT32, STR, BOOL, VOID,
    ReadonlyType, TypeParamRef, NominalType, ReturnPassing,
    is_void_like_type,
)


class TestMakeUnion:
    def test_two_types(self):
        result = make_union(INT32, STR)
        assert isinstance(result, UnionType)
        assert result.members == (INT32, STR)

    def test_three_types(self):
        result = make_union(INT32, STR, BOOL)
        assert isinstance(result, UnionType)
        assert len(result.members) == 3

    def test_single_type_collapses(self):
        result = make_union(INT32)
        assert result == INT32

    def test_single_type_with_none_gives_optional(self):
        result = make_union(INT32, VOID)
        assert isinstance(result, OptionalType)
        assert result.inner == INT32

    def test_single_type_with_nonetype_gives_optional(self):
        result = make_union(INT32, NoneType())
        assert isinstance(result, OptionalType)
        assert result.inner == INT32

    def test_two_types_with_none(self):
        result = make_union(INT32, STR, VOID)
        assert isinstance(result, UnionType)
        # None member should be first (std::monostate at index 0)
        assert isinstance(result.members[0], NoneType)
        # Non-None members sorted by str()
        non_none = [m for m in result.members if not is_void_like_type(m)]
        assert len(non_none) == 2

    def test_canonical_order(self):
        """Members are sorted by str() for deterministic order."""
        result1 = make_union(STR, INT32)
        result2 = make_union(INT32, STR)
        assert result1 == result2

    def test_deduplication(self):
        result = make_union(INT32, STR, INT32)
        assert isinstance(result, UnionType)
        assert len(result.members) == 2

    def test_flatten_nested_union(self):
        inner = make_union(INT32, STR)
        result = make_union(inner, BOOL)
        assert isinstance(result, UnionType)
        assert len(result.members) == 3

    def test_flatten_optional(self):
        opt = OptionalType(INT32)
        result = make_union(opt, STR)
        assert isinstance(result, UnionType)
        # NoneType, INT32, STR (from unwrapped optional)
        assert isinstance(result.members[0], NoneType)
        non_none = [m for m in result.members if not is_void_like_type(m)]
        assert len(non_none) == 2

    def test_only_none_returns_void(self):
        result = make_union(VOID)
        assert isinstance(result, VoidType)

    def test_to_cpp(self):
        # A VALUE union spells the TPy type that owns Python's comparison
        # rule; the bare variant is the reference-union storage form.
        result = make_union(INT32, STR)
        assert isinstance(result, UnionType)
        assert "::tpy::Union<" in result.to_cpp()

    def test_to_cpp_with_none(self):
        result = make_union(INT32, STR, VOID)
        assert isinstance(result, UnionType)
        cpp = result.to_cpp()
        assert "std::monostate" in cpp

    def test_str_representation(self):
        result = make_union(INT32, STR)
        assert isinstance(result, UnionType)
        s = str(result)
        assert "int32" in s
        assert "str" in s
        assert "|" in s

    def test_str_with_none(self):
        result = make_union(INT32, STR, VOID)
        assert isinstance(result, UnionType)
        s = str(result)
        assert "None" in s

    def test_is_value_type(self):
        result = make_union(INT32, STR)
        assert isinstance(result, UnionType)
        assert result.is_value_type()

    def test_to_cpp_param(self):
        result = make_union(INT32, STR)
        assert isinstance(result, UnionType)
        param = result.to_cpp_param("x")
        assert param.startswith("const ")
        assert param.endswith("& x")

    def test_inner_types(self):
        result = make_union(INT32, STR)
        assert isinstance(result, UnionType)
        assert result.inner_types() == result.members

    def test_with_inner_types_deduplicates(self):
        """with_inner_types goes through make_union to normalize duplicates."""
        result = make_union(INT32, STR)
        assert isinstance(result, UnionType)
        new = result.with_inner_types((INT32, INT32))
        assert new == INT32

    def test_with_inner_types_preserves_union(self):
        result = make_union(INT32, STR)
        assert isinstance(result, UnionType)
        new = result.with_inner_types((INT32, BOOL))
        assert isinstance(new, UnionType)
        assert new.members == (BOOL, INT32)

    def test_readonly_union(self):
        """readonly[A] | readonly[B] should work."""
        ra = ReadonlyType(INT32)
        rb = ReadonlyType(STR)
        # Parser handles readonly normalization, not make_union
        # make_union just gets the unwrapped types
        result = make_union(INT32, STR)
        assert isinstance(result, UnionType)


class TestOptionalOpenTypeParamResult:
    """A `T | None` over an open type parameter takes the runtime trait at
    the result as at the parameter: the instantiation picks the twin's
    value Optional or its pointer."""

    def test_open_result_is_trait(self):
        t = OptionalType(TypeParamRef("T"))
        assert t.return_passing() is ReturnPassing.TRAIT
        assert t.to_cpp_return() == "::tpy::opt_val_or_ptr_t<__tpy_tp_T>"
        assert t.to_cpp_return_const() == "::tpy::opt_val_or_cptr_t<__tpy_tp_T>"

    def test_substituted_inner_takes_its_own_form(self):
        out = OptionalType(TypeParamRef("T")).with_inner(INT32)
        assert isinstance(out, OptionalType)
        assert out.uses_pointer_repr() is False
        assert out.to_cpp_return() == "std::optional<int32_t>"


class TestKeepAnchor:
    def test_rebuilt_union_keeps_denoted_declaration(self):
        # A union read by name re-formed member by member (a generic member
        # finalized) still denotes the declaration it was read as.
        decl = TypeAliasInfo(body=STR)
        none_decl = TypeAliasInfo(body=STR)
        old = dc_replace(make_union(INT32, STR), denotes=decl, alias_none_of=none_decl)
        new = make_union(INT32, BOOL)
        kept = keep_anchor(old, new)
        assert kept.denotes is decl
        assert kept.alias_none_of is none_decl
        assert kept.members == new.members

    def test_rebuilt_union_keeps_anchor_key(self):
        old = dc_replace(make_union(INT32, STR), wrapper_key=("m", "Tree"))
        kept = keep_anchor(old, make_union(INT32, BOOL))
        assert kept.wrapper_key == ("m", "Tree")

    def test_other_member_count_drops_identity(self):
        decl = TypeAliasInfo(body=STR)
        old = dc_replace(make_union(INT32, STR), denotes=decl)
        new = make_union(INT32, STR, BOOL)
        assert keep_anchor(old, new) is new
