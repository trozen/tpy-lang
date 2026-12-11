/**
 * opt_has_value over a recursive alias's wrapper self-check.
 *
 * A wrapper holding None is None to Python, whichever slot form reaches
 * it: a pointer, an optional, or a union holding a pointer to it all
 * answer no-value as the flattened union does (`value_is_none` decides
 * every form). No generated code reaches the union form yet.
 *
 * Exits non-zero on failure; the harness treats output as the assertion.
 */
#include <cstdio>
#include <optional>
#include <utility>
#include <variant>
#include <vector>

#include "tpy/tpy.hpp"

namespace {

int failures = 0;

void check(bool ok, const char* what) {
    if (!ok) {
        std::printf("FAIL: %s\n", what);
        ++failures;
    }
}

// A recursive alias's wrapper as generated: the runtime knows it by its
// `variant_type` / `value` shape (`recursive_union_wrapper`).
struct W {
    using variant_type = ::tpy::Union<std::monostate, int, std::vector<W>>;
    variant_type value;
    template<typename A> requires std::constructible_from<variant_type, A&&>
    W(A&& v) : value(std::forward<A>(v)) {}
};

// A wrapper whose union holds no None: never None, behind any form.
struct NoNone {
    using variant_type = ::tpy::Union<int, std::vector<NoNone>>;
    variant_type value;
    template<typename A> requires std::constructible_from<variant_type, A&&>
    NoNone(A&& v) : value(std::forward<A>(v)) {}
};
static_assert(::tpy::recursive_union_wrapper<W>);
static_assert(::tpy::may_hold_none_v<W>);
static_assert(!::tpy::may_hold_none_v<NoNone>);

}  // namespace

int main() {
    W none{std::monostate{}};
    W one{1};
    check(!tpy::opt_has_value(&none), "pointer to a wrapper holding None");
    check(tpy::opt_has_value(&one), "pointer to a wrapper holding a value");
    check(!tpy::opt_has_value(static_cast<W*>(nullptr)), "null pointer");

    using Slot = tpy::Union<std::monostate, W*, double>;
    check(!tpy::opt_has_value(Slot{&none}), "union holding a pointer to a wrapper holding None");
    check(tpy::opt_has_value(Slot{&one}), "union holding a pointer to a wrapper holding a value");
    check(!tpy::opt_has_value(Slot{std::monostate{}}), "union holding None");
    check(tpy::opt_has_value(Slot{2.0}), "union holding another member");

    check(!tpy::opt_has_value(std::optional<W>{none}), "optional of a wrapper holding None");
    check(tpy::opt_has_value(std::optional<W>{one}), "optional of a wrapper holding a value");
    check(!tpy::opt_has_value(std::optional<W>{}), "empty optional");

    NoNone n{3};
    check(tpy::opt_has_value(&n), "pointer to a wrapper that cannot hold None");
    check(!tpy::value_is_none(n), "a wrapper that cannot hold None");

    if (failures == 0) {
        std::printf("ok\n");
    }
    return failures == 0 ? 0 : 1;
}
