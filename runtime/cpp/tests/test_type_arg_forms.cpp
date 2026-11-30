/**
 * Type-argument form self-check.
 *
 * At `T := readonly[C]` a function template's argument is `const C`. The
 * forms the generated code spells over an open `T` must then be the
 * concrete twin's: storage owns a `C` (`storage_t`), a borrow keeps the
 * const (`unowned_t`), a class formed at `T` is `Hold<C>` (`class_arg_t`),
 * and `Own[T]` owns a `C`. At any `T` that is not const, every form is the
 * one it was before `const C` arguments existed. A wrong form is a g++
 * error far from its cause or a silent copy, so the identities are pinned
 * here; the TU fails to compile on a break.
 */
#include <optional>
#include <string>
#include <type_traits>
#include <vector>

#include "tpy/tpy.hpp"

namespace {

using namespace tpy;

struct C {
    int v;
    C() {}
    C(const C&) = default;
    C(C&&) = default;
};
struct Agg { int a; };

template <class A, class B>
constexpr bool same = std::is_same_v<A, B>;

// A non-const `T`: `unowned_t<T>` is `storage_t<T>`, `class_arg_t<T>` is `T`.
template <class T>
constexpr bool unchanged = same<unowned_t<T>, storage_t<T>>
                           && same<class_arg_t<T>, T>;

static_assert(unchanged<int32_t> && unchanged<C> && unchanged<std::string>
              && unchanged<BigInt> && unchanged<std::vector<C>>
              && unchanged<std::optional<C>> && unchanged<C*>
              && unchanged<const C*>);
// `own_arg<X>` stays a class's identity and peels everywhere else.
static_assert(same<storage_t<own_arg<C>>, C>);
static_assert(same<unowned_t<own_arg<C>>, C>);
static_assert(same<class_arg_t<own_arg<C>>, own_arg<C>>);
static_assert(same<own_param_t<C>, C&&>);
static_assert(same<own_param_t<own_arg<C>>, C&&>);
static_assert(same<own_return_t<C>, C>);
static_assert(same<own_param_t<std::string>, std::string>);

// `T := readonly[C]`.
static_assert(same<storage_t<const C>, C>);
static_assert(same<unowned_t<const C>, const C>);
static_assert(same<class_arg_t<const C>, C>);
static_assert(same<storage_t<const own_arg<C>>, const C>);
static_assert(same<unowned_t<const own_arg<C>>, const C>);
static_assert(same<class_arg_t<const own_arg<C>>, own_arg<C>>);
static_assert(same<own_param_t<const C>, C&&>);
static_assert(same<own_param_t<const own_arg<C>>, C&&>);
static_assert(same<own_return_t<const C>, C>);
static_assert(same<own_return_t<const own_arg<C>>, C>);
static_assert(same<own_param_t<const std::string>, std::string>);
static_assert(same<opt_val_or_ptr_t<const C>, const C*>);

// An open `readonly[T]` handed on: the twin's `readonly[X]`.
static_assert(same<readonly_arg_t<C>, const C>);
static_assert(same<readonly_arg_t<const C>, const C>);
static_assert(same<readonly_arg_t<int>, int>);
static_assert(same<readonly_arg_t<const int>, int>);
static_assert(same<readonly_arg_t<own_arg<C>>, const C>);
static_assert(same<readonly_arg_t<std::string>, std::string>);

// A deduced borrow of an open `T` element is what the deduction gives at a
// `T` that is not const, and const at `T := readonly[C]`.
static_assert(same<borrow_like_t<unowned_t<C>, C&>, C&>);
static_assert(same<borrow_like_t<unowned_t<C>, C&&>, C&&>);
static_assert(same<borrow_like_t<unowned_t<C>, C*>, C*>);
static_assert(same<borrow_like_t<unowned_t<C>, C>, C>);
static_assert(same<borrow_like_t<unowned_t<own_arg<C>>, C&>, C&>);
static_assert(same<borrow_like_t<unowned_t<const C>, C&>, const C&>);
static_assert(same<borrow_like_t<unowned_t<const C>, C&&>, const C&&>);
static_assert(same<borrow_like_t<unowned_t<const C>, C*>, const C*>);
static_assert(same<borrow_like_t<unowned_t<const C>, C>, const C>);
static_assert(same<borrow_like_t<unowned_t<const C>, const C&>, const C&>);

// The bound concepts answer `const C` as they answer `C`.
static_assert(Default<const Agg>);
static_assert(Copyable<const C>);
static_assert(ValueType<const int>);
static_assert(ReferenceType<const C>);

// A fresh `-> T` result is built at a value `T` and ill-formed at a
// reference one, mutable or const: `val_or_ref_t<T>` would bind the
// temporary. The helper's static_assert reads this predicate; a body
// assertion is no constraint a requires-expression can observe.
static_assert(fresh_return_ok_v<int32_t> && fresh_return_ok_v<std::string>
              && fresh_return_ok_v<own_arg<C>>);
static_assert(!fresh_return_ok_v<C> && !fresh_return_ok_v<const C>);
static_assert((fresh_return<int32_t>(), 7) == 7);

}  // namespace

int main() { return 0; }
