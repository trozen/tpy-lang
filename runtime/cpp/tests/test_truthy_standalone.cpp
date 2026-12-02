/**
 * `tpy/truthy.hpp` included on its own, before the headers that declare
 * further truth overloads: it compiles alone, and a free `__bool__` /
 * `__len__` declared after it in the argument's namespace is still found at
 * instantiation (argument-dependent lookup), as set_ops.hpp's and a native
 * binding's are.
 *
 * Exits non-zero on failure.
 */
#include <cstdio>
#include <optional>
#include <string>
#include <vector>

#include "tpy/truthy.hpp"

namespace native {
struct Counter { int n; };
struct Shelf { int n; };
}  // namespace native

// Declared after truthy.hpp, as a later binding header would.
namespace native {
inline bool __bool__(const Counter& c) { return c.n != 0; }
inline int32_t __len__(const Shelf& s) { return s.n; }
}  // namespace native

int main() {
    int failures = 0;
    auto check = [&](bool ok, const char* what) {
        if (!ok) {
            std::printf("FAIL: %s\n", what);
            ++failures;
        }
    };
    check(!::tpy::truthy(std::string()) && ::tpy::truthy(std::vector<int>{1}), "builtin storage");
    check(!::tpy::truthy(std::optional<int>{0}) && ::tpy::truthy(std::optional<int>{2}), "optional");
    check(!::tpy::truthy(native::Counter{0}) && ::tpy::truthy(native::Counter{1}), "late free __bool__");
    check(!::tpy::truthy(native::Shelf{0}) && ::tpy::truthy(native::Shelf{3}), "late free __len__");
    native::Counter c{0};
    check(!::tpy::truthy(&c), "pointer to a late __bool__ type");
    return failures == 0 ? 0 : 1;
}
