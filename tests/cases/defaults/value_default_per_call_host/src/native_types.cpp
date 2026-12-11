// A C++ host translation unit: includes the generated header, passes the
// per-call default and leaves the constant one to the declaration.
#include "main.hpp"

int64_t host_wait() {
    return ::tpyapp::main::wait(::tpyapp::main::Dur(20))
        + ::tpyapp::main::scaled();
}
