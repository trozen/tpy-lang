"""The two NON-BODY constant positions: a class constant's default and a
`Final` global's initializer.

Neither is a body -- no statements, no scope, no flush point -- but both
render through the same expression dispatch a body uses, so they route
through THIR rather than growing a second constant renderer beside the
overflow-checked arithmetic one.

Each pin emits the module and asserts the C++ the position renders; a shape
the constant family does not cover rejects at its own component rather than
lowering against the literal's own type.
"""

from __future__ import annotations

from .testutil import _assert_byte_identical, _assert_rejects_at, _strict_reject

PRELUDE = "from typing import Final\nfrom tpy import char, int32\n"


class TestFinalGlobalScalars:
    """Coerced literals -- the bulk of the domain. The declared slot drives
    the spelling, so `Final[int]` wraps in `::tpy::BigInt` where `Final[int32]`
    stays bare."""

    SRC = PRELUDE + (
        "MAX_SIZE: Final[int32] = 100\n"
        "NEG_VAL: Final[int32] = -42\n"
        "PI: Final[float] = 3.14159\n"
        "DEBUG: Final[bool] = True\n"
        "NAME: Final[str] = \"hello\"\n"
        "LETTER: Final[char] = \"A\"\n"
        "BIG: Final[int] = 100\n"
        "\n"
        "def main() -> None:\n"
        "    print(MAX_SIZE)\n"
        "    print(BIG)\n"
        "    print(LETTER)\n"
        "\n"
        "main()\n"
    )

    def test_byte_identical(self):
        thir = _assert_byte_identical(self.SRC)
        # The two slot-driven renders the position exists for: a char slot
        # turns a str literal into a character literal, a BigInt slot wraps.
        assert "inline constexpr char LETTER = 'A';" in thir[0]
        assert "inline const ::tpy::BigInt BIG = ::tpy::BigInt(100);" in thir[0]


class TestFinalGlobalArithmetic:
    """Binops over sibling `Final` names -- the reason this position routes
    instead of getting a dedicated renderer. The names read bare, exactly as
    a read-only value global does inside a function body."""

    SRC = (
        "from typing import Final\n"
        "A: Final[int] = 100\n"
        "B: Final[int] = 7\n"
        "SUM: Final[int] = A + B\n"
        "NESTED: Final[int] = (A + B) * 10 - 1\n"
        "\n"
        "def main() -> None:\n"
        "    print(SUM)\n"
        "    print(NESTED)\n"
        "\n"
        "main()\n"
    )

    def test_byte_identical(self):
        thir = _assert_byte_identical(self.SRC)
        assert "inline const ::tpy::BigInt SUM = ((A) + (B));" in thir[0]


class TestFinalGlobalOverflowChecked:
    """The fixed-width sibling: the same names, but the slot re-resolves the
    operator so the render is the overflow-checked template."""

    SRC = PRELUDE + (
        "BASE: Final[int32] = 10\n"
        "DOUBLE: Final[int32] = BASE * 2\n"
        "\n"
        "def main() -> None:\n"
        "    print(DOUBLE)\n"
        "\n"
        "main()\n"
    )

    def test_byte_identical(self):
        thir = _assert_byte_identical(self.SRC)
        assert ("inline constexpr int32_t DOUBLE = "
                "(::tpy::mul_check<int32_t>(BASE, 2));") in thir[0]


class TestClassConstants:
    """A class body's constants see each other in declaration order, on top
    of the module's `Final` globals."""

    SRC = PRELUDE + (
        "LIMIT: Final[int32] = 3\n"
        "\n"
        "\n"
        "class Limits:\n"
        "    BASE: Final[int32] = 10\n"
        "    DOUBLE: Final[int32] = BASE * 2\n"
        "    TRIPLE: Final[int32] = BASE + DOUBLE\n"
        "    SCALED: Final[int32] = BASE * LIMIT\n"
        "    LABEL: Final[str] = \"limits\"\n"
        "\n"
        "\n"
        "def main() -> None:\n"
        "    print(Limits.TRIPLE)\n"
        "    print(Limits.SCALED)\n"
        "    print(Limits.LABEL)\n"
        "\n"
        "main()\n"
    )

    def test_byte_identical(self):
        thir = _assert_byte_identical(self.SRC)
        assert ("static constexpr int32_t TRIPLE = "
                "(::tpy::add_check<int32_t>(BASE, DOUBLE));") in thir[0]
        # The module-level Final is in scope inside the class body too,
        # spelled by its namespace so no class member of its name hides it.
        assert ("static constexpr int32_t SCALED = "
                "(::tpy::mul_check<int32_t>(BASE, ::tpyapp::main::LIMIT));"
                ) in thir[0]


class TestTupleConstant:
    """A tuple constant is the one shape whose element FORM the declared slot
    decides: `Final[tuple[str, ...]]` elements are static `std::string_view`,
    where the literal's own resolved type would give owned `std::string`."""

    SRC = PRELUDE + (
        "class Version:\n"
        "    SEMVER: Final[tuple[int32, int32, int32]] = (1, 2, 3)\n"
        "    LABEL: Final[tuple[str, bool]] = (\"alpha\", True)\n"
        "\n"
        "\n"
        "def main() -> None:\n"
        "    major, minor, patch = Version.SEMVER\n"
        "    print(major + minor + patch)\n"
        "    name, stable = Version.LABEL\n"
        "    print(name)\n"
        "    print(stable)\n"
        "\n"
        "main()\n"
    )

    def test_byte_identical(self):
        thir = _assert_byte_identical(self.SRC)
        assert ("static constexpr std::tuple<std::string_view, bool> LABEL = "
                "std::tuple<std::string_view, bool>{\"alpha\", true};"
                ) in thir[0]


MACRO_MOD = '''"""Emits constant literals a Final initializer splices in place."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import CallMacroContext, Expr, call_macro, ast


@call_macro
def build_pair(ctx: CallMacroContext) -> Expr:
    return ast.tuple_lit([ast.int_lit(1), ast.str_lit("dev")])


@call_macro
def build_count(ctx: CallMacroContext) -> Expr:
    return ast.int_lit(7)
'''


class TestMacroExpandedConstant:
    """A `@call_macro` initializer: the AST renders the expansion in place
    and carries the declared slot INTO it, so the position must too. The
    general THIR macro arm lowers its expansion target-less, which a tuple
    expansion would render with the literal's own element types
    (`std::string` where the slot says `std::string_view`)."""

    SRC = PRELUDE + (
        "from constmacro import build_pair, build_count\n"
        "PAIR: Final[tuple[int32, str]] = build_pair()\n"
        "COUNT: Final[int32] = build_count()\n"
        "\n"
        "def main() -> None:\n"
        "    print(COUNT)\n"
        "\n"
        "main()\n"
    )

    @staticmethod
    def _libs(tmp_path):
        (tmp_path / "constmacro.py").write_text(MACRO_MOD)
        return [tmp_path]

    def test_byte_identical(self, tmp_path):
        thir = _assert_byte_identical(
            self.SRC, extra_lib_dirs=self._libs(tmp_path))
        assert ("inline constexpr std::tuple<int32_t, std::string_view> PAIR = "
                "std::tuple<int32_t, std::string_view>{1, \"dev\"};"
                ) in thir[0]


class TestPrimitiveConstructorCall:
    """One-arg primitive constructors -- the third-largest slice of the
    domain -- route through the ordinary call arms."""

    SRC = PRELUDE + (
        "from tpy import float32, int64, uint8\n"
        "SMALL: Final[int32] = int32(42)\n"
        "BIG: Final[int64] = int64(SMALL)\n"
        "BYTE: Final[uint8] = uint8(255)\n"
        "HALF: Final[float32] = float32(0.5)\n"
        "FLAG: Final[bool] = bool(1)\n"
        "\n"
        "def main() -> None:\n"
        "    print(BIG)\n"
        "    print(HALF)\n"
        "    print(FLAG)\n"
        "    print(BYTE)\n"
        "\n"
        "main()\n"
    )

    def test_byte_identical(self):
        thir = _assert_byte_identical(self.SRC)
        assert ("inline constexpr int64_t BIG = "
                "::tpy::int_cast_check<int64_t>(SMALL);") in thir[0]


class TestCharConstructor:
    """`char(65)` is a value-scalar type constructor like the fixed-int ones;
    the constant position renders it as a `::tpy::chr` call."""

    SRC = PRELUDE + (
        "CH: Final[char] = char(65)\n"
        "\n"
        "def main() -> None:\n"
        "    print(CH)\n"
        "\n"
        "main()\n"
    )

    def test_byte_identical(self):
        thir = _assert_byte_identical(self.SRC)
        assert "inline constexpr char CH = ::tpy::chr(65);" in thir[0]


class TestClassConstantPosition:
    """The class-constant position takes the same render as the Final global,
    and keys its own component when either does reject."""

    SRC = PRELUDE + (
        "class Codes:\n"
        "    CH: Final[char] = char(65)\n"
        "\n"
        "\n"
        "def main() -> None:\n"
        "    print(Codes.CH)\n"
        "\n"
        "main()\n"
    )

    def test_byte_identical(self):
        hpp, _cpp = _assert_byte_identical(self.SRC)
        assert "static constexpr char CH = ::tpy::chr(65);" in hpp


class TestNonfiniteFloat:
    """A float literal that overflows to infinity (`math.inf` is spelled this
    way) has no C++ literal form; the constant position folds it to the
    constexpr `numeric_limits` spelling."""

    SRC = (
        "from typing import Final\n"
        "MY_INF: Final[float] = 1e309\n"
        "MY_NEG_INF: Final[float] = -1e309\n"
        "MY_NAN: Final[float] = float(\"nan\")\n"
        "\n"
        "def main() -> None:\n"
        "    print(MY_INF > 1.0)\n"
        "    print(MY_NEG_INF < 1.0)\n"
        "    print(MY_NAN != MY_NAN)\n"
        "\n"
        "main()\n"
    )

    def test_byte_identical(self):
        hpp, cpp = _assert_byte_identical(self.SRC)
        both = hpp + cpp
        assert ("inline constexpr double MY_INF = "
                "std::numeric_limits<double>::infinity();") in both
        assert ("inline constexpr double MY_NAN = "
                "std::numeric_limits<double>::quiet_NaN();") in both


class TestTupleSlotOutsideConstantFamily:
    """Boundary: a tuple element the constant family does not cover (a `char`
    element -- neither scalar nor str) rejects at the slot rather than
    lowering against the literal's own type, which is where a diverging
    element form would come from."""

    SRC = PRELUDE + (
        "PAIR: Final[tuple[char, int32]] = (char(65), 1)\n"
        "\n"
        "def main() -> None:\n"
        "    pass\n"
        "\n"
        "main()\n"
    )

    def test_rejects_at_the_slot(self):
        err, reasons = _strict_reject(self.SRC)
        assert err.component == "final_global"
        _assert_rejects_at(reasons, "final_global:const.tuple_slot")
