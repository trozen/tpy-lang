/**
 * slot_write self-check.
 *
 * Pins the contract of `::tpy::slot_write`, the one write of a value into an
 * owning `std::optional` slot a local points into:
 *
 *   1. An assignable payload is assigned: one move-assignment per write.
 *   2. A payload without assignment (a raw-lock holder, a frame) is rebuilt:
 *      a prvalue source costs one move into an empty AND an engaged slot.
 *   3. A source aliasing the payload (`std::move(*slot)`, a view of it) is
 *      read before the old payload goes.
 *   4. An optional source writes its value when engaged and empties the slot
 *      when empty.
 *   5. `reseat_result`'s write lands a call result with one move; a source
 *      that converts is built first, so a throwing conversion keeps the old
 *      payload.
 *   6. A payload without assignment built from a source only explicitly
 *      (an `explicit` converting constructor) is built first, also from a
 *      view of its own payload.
 *   7. `opt_write_fresh` over a payload without assignment keeps a source
 *      aliasing the payload valid, at the pointer and the value form.
 *   8. A move that throws after the old payload is gone panics (exit 1
 *      with a message): the slot is never left empty under a published
 *      pointer.
 *
 * Exits non-zero on failure.
 */
#include <cstdio>
#include <optional>
#include <stdexcept>
#include <string>
#include <span>
#include <vector>

// This header alone, not tpy.hpp: a TU that reaches slot_write only through
// it must still find the panic its failed landing ends in.
#include "tpy/type_traits.hpp"

#if defined(__unix__) || defined(__APPLE__)
#include <sys/wait.h>
#include <unistd.h>
#define SLOT_WRITE_HAS_FORK 1
#endif

namespace {

int failures = 0;

void check(bool ok, const char* what) {
    if (!ok) {
        std::printf("FAIL: %s\n", what);
        ++failures;
    }
}

struct Asg {
    static inline int mv = 0, ma = 0;
    int n = 0;
    Asg() = default;
    explicit Asg(int v) : n(v) {}
    Asg(Asg&& o) noexcept : n(o.n) { ++mv; }
    Asg& operator=(Asg&& o) noexcept { n = o.n; ++ma; return *this; }
};

struct Lock {
    static inline int mv = 0;
    int n = 0;
    Lock() = default;
    explicit Lock(int v) : n(v) {}
    Lock(Lock&& o) noexcept : n(o.n) { ++mv; }
    Lock& operator=(Lock&&) = delete;
    ~Lock() { n = -777; }
};

struct Buf {
    std::vector<int> v;
    Buf() = default;
    explicit Buf(std::span<const int> s) : v(s.begin(), s.end()) {}
    Buf(Buf&&) noexcept = default;
    Buf& operator=(Buf&&) noexcept = default;
};

// A holder without assignment whose only converting constructor is explicit.
struct ViewLock {
    std::vector<int> v;
    explicit ViewLock(std::span<const int> s) : v(s.begin(), s.end()) {}
    ViewLock(ViewLock&&) noexcept = default;
    ViewLock& operator=(ViewLock&&) = delete;
};

struct Boom {};

struct Fragile {
    int n = 0;
    explicit Fragile(int v) : n(v) {}
    Fragile(Boom) { throw std::runtime_error("boom"); }
    Fragile(Fragile&& o) noexcept : n(o.n) {}
    Fragile& operator=(Fragile&&) = delete;
};

// Its move throws when armed: the throw lands after the old payload is gone.
struct ThrowMove {
    static inline bool armed = false;
    int n = 0;
    explicit ThrowMove(int v) : n(v) {}
    ThrowMove(ThrowMove&& o) : n(o.n) {
        if (armed) throw std::runtime_error("move");
    }
    ThrowMove& operator=(ThrowMove&&) = delete;
};

Lock make_lock(int n) { return Lock(n); }

std::optional<Lock> make_opt(int n) {
    if (n > 0) return Lock(n);
    return std::nullopt;
}

static_assert(!std::is_assignable_v<std::optional<Lock>&, Lock&&>);

}  // namespace

int main() {
    {
        std::optional<Asg> s;
        ::tpy::slot_write(s, Asg(1));
        Asg::mv = Asg::ma = 0;
        ::tpy::slot_write(s, Asg(2));
        check(s->n == 2 && Asg::ma == 1 && Asg::mv == 0,
              "assignable payload: one move-assignment");
    }
    {
        std::optional<Lock> s;
        Lock::mv = 0;
        ::tpy::slot_write(s, make_lock(1));
        int first = Lock::mv;
        Lock::mv = 0;
        ::tpy::slot_write(s, make_lock(2));
        check(first == 1 && Lock::mv == 1 && s->n == 2,
              "no-assignment payload, prvalue: one move empty and engaged");
    }
    {
        std::optional<Lock> s(std::in_place, 5);
        ::tpy::slot_write(s, std::move(*s));
        check(s->n == 5, "no-assignment payload, its own xvalue");
    }
    {
        std::optional<Buf> s(std::in_place);
        s->v = {1, 2, 3};
        ::tpy::slot_write(s, std::span<const int>(s->v.data() + 1, 2));
        check(s->v.size() == 2 && s->v[0] == 2 && s->v[1] == 3,
              "converting source viewing the payload");
    }
    {
        std::optional<Lock> s(std::in_place, 1);
        ::tpy::slot_write(s, make_opt(3));
        check(s.has_value() && s->n == 3, "optional source, engaged");
        ::tpy::slot_write(s, make_opt(0));
        check(!s.has_value(), "optional source, empty");
    }
    {
        std::optional<Lock> s(std::in_place, 1);
        Lock* p = &*s;
        Lock::mv = 0;
        ::tpy::reseat_result<Lock>(p, s, make_lock(4));
        check(Lock::mv == 1 && p == &*s && p->n == 4,
              "reseat_result: one move into a no-assignment payload");
    }
    {
        std::optional<int> s;
        int* p = nullptr;
        ::tpy::opt_write_fresh(p, s, std::optional<int>(7));
        check(p != nullptr && *p == 7, "opt_write_fresh pointer form, engaged");
        ::tpy::opt_write_fresh(p, s, std::optional<int>());
        check(p == nullptr && s.has_value(),
              "opt_write_fresh pointer form, empty keeps the storage");
    }
    {
        int a[] = {7, 8};
        std::optional<ViewLock> s;
        ::tpy::slot_write(s, std::span<const int>(a));
        check(s->v.size() == 2 && s->v[0] == 7,
              "explicit converting constructor, empty slot");
        ::tpy::slot_write(s, std::span<const int>(s->v.data() + 1, 1));
        check(s->v.size() == 1 && s->v[0] == 8,
              "explicit converting constructor, view of the payload");
        ViewLock* p = nullptr;
        std::optional<ViewLock> slot;
        ::tpy::opt_write_fresh(p, slot, std::span<const int>(a));
        check(p == &*slot && p->v[0] == 7,
              "opt_write_fresh, explicit converting constructor");
    }
    {
        std::optional<Fragile> s(std::in_place, 3);
        Fragile* p = &*s;
        bool threw = false;
        try {
            ::tpy::reseat_result<Fragile>(p, s, Boom{});
        } catch (const std::runtime_error&) {
            threw = true;
        }
        check(threw && s.has_value() && p == &*s && s->n == 3,
              "reseat_result, throwing conversion keeps the old payload");
    }
    {
        std::optional<Lock> s(std::in_place, 6);
        Lock* p = &*s;
        ::tpy::opt_write_fresh(p, s, std::move(*s));
        check(p == &*s && p->n == 6,
              "opt_write_fresh pointer form, no-assignment self-alias");
        std::optional<Lock> d(std::in_place, 9);
        std::optional<std::monostate> none;
        ::tpy::opt_write_fresh(d, none, std::move(*d));
        check(d.has_value() && d->n == 9,
              "opt_write_fresh value form, no-assignment self-alias");
    }
#ifdef SLOT_WRITE_HAS_FORK
    {
        std::fflush(stdout);
        std::fflush(stderr);
        int err_pipe[2];
        bool piped = pipe(err_pipe) == 0;
        check(piped, "pipe for the panic message");
        pid_t pid = fork();
        if (pid == 0) {
            if (piped) {
                close(err_pipe[0]);
                // With stderr closed, the write end may already be fd 2.
                if (err_pipe[1] != 2) {
                    dup2(err_pipe[1], 2);
                    close(err_pipe[1]);
                }
            }
            std::optional<ThrowMove> s(std::in_place, 1);
            ThrowMove* p = &*s;
            ThrowMove::armed = true;
            try {
                p = &*::tpy::slot_write(s, ThrowMove(2));
            } catch (...) {
            }
            std::printf("survived: engaged=%d pointer_nonnull=%d\n",
                        int(s.has_value()), int(p != nullptr));
            std::fflush(stdout);
            _exit(3);
        }
        std::string err;
        if (piped) {
            close(err_pipe[1]);
            char buf[256];
            for (ssize_t n; (n = read(err_pipe[0], buf, sizeof buf)) > 0;)
                err.append(buf, size_t(n));
            close(err_pipe[0]);
        }
        int status = 0;
        waitpid(pid, &status, 0);
        check(WIFEXITED(status) && WEXITSTATUS(status) == 1,
              "a throwing move after the reset panics");
        if (piped)
            check(err == "TurboPython panic: moving a value into its "
                         "storage raised after the old value was released\n",
                  "the panic names the failed landing");
    }
#endif
    if (failures == 0) std::puts("ok");
    return failures == 0 ? 0 : 1;
}
