"""The C++ spelling of a Python identifier (`escape_cpp_name`). Template parameters
are compiler-owned names (`type_param_cpp_name`). A module's name takes its C++
namespace (`module_to_cpp_namespace`), which a reference from another
module spells in full (`qualified_cpp_name`)."""

from __future__ import annotations

import re

from .compilation_context import get_current_compiler

# The words that C++ keeps for itself.
CPP_RESERVED_WORDS: frozenset[str] = frozenset({
    # C++ keywords
    "alignas", "alignof", "and", "and_eq", "asm", "auto", "bitand", "bitor",
    "bool", "break", "case", "catch", "char", "char8_t", "char16_t", "char32_t",
    "class", "compl", "concept", "const", "consteval", "constexpr", "constinit",
    "const_cast", "continue", "co_await", "co_return", "co_yield",
    "decltype", "default", "delete", "do", "double", "dynamic_cast",
    "else", "enum", "explicit", "export", "extern",
    "false", "float", "for", "friend", "goto",
    "if", "inline", "int", "long", "mutable",
    "namespace", "new", "noexcept", "not", "not_eq", "nullptr",
    "operator", "or", "or_eq",
    "private", "protected", "public",
    "register", "reinterpret_cast", "requires", "return",
    "short", "signed", "sizeof", "static", "static_assert", "static_cast",
    "struct", "switch",
    "template", "this", "thread_local", "throw", "true", "try", "typedef",
    "typeid", "typename",
    "union", "unsigned", "using",
    "virtual", "void", "volatile",
    "wchar_t", "while",
    "xor", "xor_eq",
})


# The macros that `<tpy/tpy.hpp>` brings, from the C library most of them: a name of
# the program would be replaced by their text. Those of the shape that C++ keeps for
# itself are left out, as no name is written so.
_MACROS = frozenset("""
    ADJ_ESTERROR ADJ_FREQUENCY ADJ_MAXERROR ADJ_MICRO ADJ_NANO ADJ_OFFSET ADJ_OFFSET_SINGLESHOT
    ADJ_OFFSET_SS_READ ADJ_SETOFFSET ADJ_STATUS ADJ_TAI ADJ_TICK ADJ_TIMECONST
    AIO_PRIO_DELTA_MAX ATOMIC_BOOL_LOCK_FREE ATOMIC_CHAR16_T_LOCK_FREE ATOMIC_CHAR32_T_LOCK_FREE
    ATOMIC_CHAR8_T_LOCK_FREE ATOMIC_CHAR_LOCK_FREE ATOMIC_FLAG_INIT ATOMIC_INT_LOCK_FREE
    ATOMIC_LLONG_LOCK_FREE ATOMIC_LONG_LOCK_FREE ATOMIC_POINTER_LOCK_FREE ATOMIC_SHORT_LOCK_FREE
    ATOMIC_VAR_INIT ATOMIC_WCHAR_T_LOCK_FREE BC_BASE_MAX BC_DIM_MAX BC_SCALE_MAX BC_STRING_MAX
    BIG_ENDIAN BOOL_MAX BOOL_WIDTH BUFSIZ BUS_ADRALN BUS_ADRERR BUS_MCEERR_AO BUS_MCEERR_AR
    BUS_OBJERR BYTE_ORDER CHARCLASS_NAME_MAX CHAR_BIT CHAR_MAX CHAR_MIN CHAR_WIDTH CLD_CONTINUED
    CLD_DUMPED CLD_EXITED CLD_KILLED CLD_STOPPED CLD_TRAPPED CLOCKS_PER_SEC CLOCK_BOOTTIME
    CLOCK_BOOTTIME_ALARM CLOCK_MONOTONIC CLOCK_MONOTONIC_COARSE CLOCK_MONOTONIC_RAW
    CLOCK_PROCESS_CPUTIME_ID CLOCK_REALTIME CLOCK_REALTIME_ALARM CLOCK_REALTIME_COARSE CLOCK_TAI
    CLOCK_THREAD_CPUTIME_ID CLONE_CHILD_CLEARTID CLONE_CHILD_SETTID CLONE_DETACHED CLONE_FILES
    CLONE_FS CLONE_IO CLONE_NEWCGROUP CLONE_NEWIPC CLONE_NEWNET CLONE_NEWNS CLONE_NEWPID
    CLONE_NEWTIME CLONE_NEWUSER CLONE_NEWUTS CLONE_PARENT CLONE_PARENT_SETTID CLONE_PIDFD
    CLONE_PTRACE CLONE_SETTLS CLONE_SIGHAND CLONE_SYSVSEM CLONE_THREAD CLONE_UNTRACED
    CLONE_VFORK CLONE_VM CLOSE_RANGE_CLOEXEC CLOSE_RANGE_UNSHARE COLL_WEIGHTS_MAX CPU_ALLOC
    CPU_ALLOC_SIZE CPU_AND CPU_AND_S CPU_CLR CPU_CLR_S CPU_COUNT CPU_COUNT_S CPU_EQUAL
    CPU_EQUAL_S CPU_FREE CPU_ISSET CPU_ISSET_S CPU_OR CPU_OR_S CPU_SET CPU_SETSIZE CPU_SET_S
    CPU_XOR CPU_XOR_S CPU_ZERO CPU_ZERO_S CSIGNAL DELAYTIMER_MAX E2BIG EACCES EADDRINUSE
    EADDRNOTAVAIL EADV EAFNOSUPPORT EAGAIN EALREADY EBADE EBADF EBADFD EBADMSG EBADR EBADRQC
    EBADSLT EBFONT EBUSY ECANCELED ECHILD ECHRNG ECOMM ECONNABORTED ECONNREFUSED ECONNRESET
    EDEADLK EDEADLOCK EDESTADDRREQ EDOM EDOTDOT EDQUOT EEXIST EFAULT EFBIG EHOSTDOWN
    EHOSTUNREACH EHWPOISON EIDRM EILSEQ EINPROGRESS EINTR EINVAL EIO EISCONN EISDIR EISNAM
    EKEYEXPIRED EKEYREJECTED EKEYREVOKED EL2HLT EL2NSYNC EL3HLT EL3RST ELF_NGREG ELF_PRARGSZ
    ELIBACC ELIBBAD ELIBEXEC ELIBMAX ELIBSCN ELNRNG ELOOP EMEDIUMTYPE EMFILE EMLINK EMSGSIZE
    EMULTIHOP ENAMETOOLONG ENAVAIL ENETDOWN ENETRESET ENETUNREACH ENFILE ENOANO ENOBUFS ENOCSI
    ENODATA ENODEV ENOENT ENOEXEC ENOKEY ENOLCK ENOLINK ENOMEDIUM ENOMEM ENOMSG ENONET ENOPKG
    ENOPROTOOPT ENOSPC ENOSR ENOSTR ENOSYS ENOTBLK ENOTCONN ENOTDIR ENOTEMPTY ENOTNAM
    ENOTRECOVERABLE ENOTSOCK ENOTSUP ENOTTY ENOTUNIQ ENXIO EOF EOPNOTSUPP EOVERFLOW EOWNERDEAD
    EPERM EPFNOSUPPORT EPIPE EPROTO EPROTONOSUPPORT EPROTOTYPE ERANGE EREMCHG EREMOTE EREMOTEIO
    ERESTART ERFKILL EROFS ESHUTDOWN ESOCKTNOSUPPORT ESPIPE ESRCH ESRMNT ESR_MAGIC ESTALE
    ESTRPIPE ETIME ETIMEDOUT ETOOMANYREFS ETXTBSY EUCLEAN EUNATCH EUSERS EWOULDBLOCK EXDEV
    EXFULL EXIT_FAILURE EXIT_SUCCESS EXPR_NEST_MAX EXTRA_MAGIC FD_CLR FD_ISSET FD_SET FD_SETSIZE
    FD_ZERO FILENAME_MAX FOPEN_MAX FPE_CONDTRAP FPE_FLTDIV FPE_FLTINV FPE_FLTOVF FPE_FLTRES
    FPE_FLTSUB FPE_FLTUND FPE_FLTUNK FPE_INTDIV FPE_INTOVF FPSIMD_MAGIC FP_FAST_FMA FP_FAST_FMAF
    FP_ILOGB0 FP_ILOGBNAN FP_INFINITE FP_INT_DOWNWARD FP_INT_TONEAREST FP_INT_TONEARESTFROMZERO
    FP_INT_TOWARDZERO FP_INT_UPWARD FP_LLOGB0 FP_LLOGBNAN FP_NAN FP_NORMAL FP_SUBNORMAL
    FP_XSTATE_MAGIC1 FP_XSTATE_MAGIC2 FP_XSTATE_MAGIC2_SIZE FP_ZERO F_LOCK F_OK F_TEST F_TLOCK
    F_ULOCK HOST_NAME_MAX ILL_BADIADDR ILL_BADSTK ILL_COPROC ILL_ILLADR ILL_ILLOPC ILL_ILLOPN
    ILL_ILLTRP ILL_PRVOPC ILL_PRVREG INFINITY INT16_C INT16_MAX INT16_MIN INT16_WIDTH INT32_C
    INT32_MAX INT32_MIN INT32_WIDTH INT64_C INT64_MAX INT64_MIN INT64_WIDTH INT8_C INT8_MAX
    INT8_MIN INT8_WIDTH INTMAX_C INTMAX_MAX INTMAX_MIN INTMAX_WIDTH INTPTR_MAX INTPTR_MIN
    INTPTR_WIDTH INT_FAST16_MAX INT_FAST16_MIN INT_FAST16_WIDTH INT_FAST32_MAX INT_FAST32_MIN
    INT_FAST32_WIDTH INT_FAST64_MAX INT_FAST64_MIN INT_FAST64_WIDTH INT_FAST8_MAX INT_FAST8_MIN
    INT_FAST8_WIDTH INT_LEAST16_MAX INT_LEAST16_MIN INT_LEAST16_WIDTH INT_LEAST32_MAX
    INT_LEAST32_MIN INT_LEAST32_WIDTH INT_LEAST64_MAX INT_LEAST64_MIN INT_LEAST64_WIDTH
    INT_LEAST8_MAX INT_LEAST8_MIN INT_LEAST8_WIDTH INT_MAX INT_MIN INT_WIDTH IOV_MAX ITIMER_PROF
    ITIMER_REAL ITIMER_VIRTUAL LC_ADDRESS LC_ADDRESS_MASK LC_ALL LC_ALL_MASK LC_COLLATE
    LC_COLLATE_MASK LC_CTYPE LC_CTYPE_MASK LC_GLOBAL_LOCALE LC_IDENTIFICATION
    LC_IDENTIFICATION_MASK LC_MEASUREMENT LC_MEASUREMENT_MASK LC_MESSAGES LC_MESSAGES_MASK
    LC_MONETARY LC_MONETARY_MASK LC_NAME LC_NAME_MASK LC_NUMERIC LC_NUMERIC_MASK LC_PAPER
    LC_PAPER_MASK LC_TELEPHONE LC_TELEPHONE_MASK LC_TIME LC_TIME_MASK LINE_MAX LITTLE_ENDIAN
    LLONG_MAX LLONG_MIN LLONG_WIDTH LOGIN_NAME_MAX LONG_BIT LONG_LONG_MAX LONG_LONG_MIN LONG_MAX
    LONG_MIN LONG_WIDTH L_INCR L_SET L_XTND L_ctermid L_cuserid L_tmpnam MATH_ERREXCEPT
    MATH_ERRNO MAXFLOAT MAX_CANON MAX_INPUT MB_CUR_MAX MB_LEN_MAX MINSIGSTKSZ MOD_CLKA MOD_CLKB
    MOD_ESTERROR MOD_FREQUENCY MOD_MAXERROR MOD_MICRO MOD_NANO MOD_OFFSET MOD_STATUS MOD_TAI
    MOD_TIMECONST MQ_PRIO_MAX NAME_MAX NAN NFDBITS NGREG NGROUPS_MAX NL_ARGMAX NL_LANGMAX
    NL_MSGMAX NL_NMAX NL_SETMAX NL_TEXTMAX NSIG NULL NZERO PATH_MAX PDP_ENDIAN PIPE_BUF POLL_ERR
    POLL_HUP POLL_IN POLL_MSG POLL_OUT POLL_PRI PTHREAD_ADAPTIVE_MUTEX_INITIALIZER_NP
    PTHREAD_ATTR_NO_SIGMASK_NP PTHREAD_BARRIER_SERIAL_THREAD PTHREAD_CANCELED
    PTHREAD_CANCEL_ASYNCHRONOUS PTHREAD_CANCEL_DEFERRED PTHREAD_CANCEL_DISABLE
    PTHREAD_CANCEL_ENABLE PTHREAD_COND_INITIALIZER PTHREAD_CREATE_DETACHED
    PTHREAD_CREATE_JOINABLE PTHREAD_DESTRUCTOR_ITERATIONS
    PTHREAD_ERRORCHECK_MUTEX_INITIALIZER_NP PTHREAD_EXPLICIT_SCHED PTHREAD_INHERIT_SCHED
    PTHREAD_KEYS_MAX PTHREAD_MUTEX_INITIALIZER PTHREAD_ONCE_INIT PTHREAD_PROCESS_PRIVATE
    PTHREAD_PROCESS_SHARED PTHREAD_RECURSIVE_MUTEX_INITIALIZER_NP PTHREAD_RWLOCK_INITIALIZER
    PTHREAD_RWLOCK_WRITER_NONRECURSIVE_INITIALIZER_NP PTHREAD_SCOPE_PROCESS PTHREAD_SCOPE_SYSTEM
    PTHREAD_STACK_MIN PTRDIFF_MAX PTRDIFF_MIN PTRDIFF_WIDTH P_tmpdir RAND_MAX RENAME_EXCHANGE
    RENAME_NOREPLACE RENAME_WHITEOUT RE_DUP_MAX RTSIG_MAX R_OK SA_INTERRUPT SA_NOCLDSTOP
    SA_NOCLDWAIT SA_NODEFER SA_NOMASK SA_ONESHOT SA_ONSTACK SA_RESETHAND SA_RESTART SA_SIGINFO
    SA_STACK SCHAR_MAX SCHAR_MIN SCHAR_WIDTH SCHED_ATTR_SIZE_VER0 SCHED_ATTR_SIZE_VER1
    SCHED_BATCH SCHED_DEADLINE SCHED_EXT SCHED_FIFO SCHED_FLAG_DL_OVERRUN SCHED_FLAG_KEEP_ALL
    SCHED_FLAG_KEEP_PARAMS SCHED_FLAG_KEEP_POLICY SCHED_FLAG_RECLAIM SCHED_FLAG_RESET_ON_FORK
    SCHED_FLAG_UTIL_CLAMP SCHED_FLAG_UTIL_CLAMP_MAX SCHED_FLAG_UTIL_CLAMP_MIN SCHED_IDLE
    SCHED_ISO SCHED_NORMAL SCHED_OTHER SCHED_RESET_ON_FORK SCHED_RR SEEK_CUR SEEK_DATA SEEK_END
    SEEK_HOLE SEEK_SET SEGV_ACCADI SEGV_ACCERR SEGV_ADIDERR SEGV_ADIPERR SEGV_BNDERR SEGV_CPERR
    SEGV_MAPERR SEGV_MTEAERR SEGV_MTESERR SEGV_PKUERR SEM_FAILED SEM_VALUE_MAX SHRT_MAX SHRT_MIN
    SHRT_WIDTH SIGABRT SIGALRM SIGBUS SIGCHLD SIGCLD SIGCONT SIGEV_NONE SIGEV_SIGNAL
    SIGEV_THREAD SIGEV_THREAD_ID SIGFPE SIGHUP SIGILL SIGINT SIGIO SIGIOT SIGKILL SIGPIPE
    SIGPOLL SIGPROF SIGPWR SIGQUIT SIGRTMAX SIGRTMIN SIGSEGV SIGSTKFLT SIGSTKSZ SIGSTOP SIGSYS
    SIGTERM SIGTRAP SIGTSTP SIGTTIN SIGTTOU SIGURG SIGUSR1 SIGUSR2 SIGVTALRM SIGWINCH SIGXCPU
    SIGXFSZ SIG_ATOMIC_MAX SIG_ATOMIC_MIN SIG_ATOMIC_WIDTH SIG_BLOCK SIG_DFL SIG_ERR SIG_HOLD
    SIG_IGN SIG_SETMASK SIG_UNBLOCK SIZE_MAX SIZE_WIDTH SI_ASYNCIO SI_ASYNCNL SI_DETHREAD
    SI_KERNEL SI_MESGQ SI_QUEUE SI_SIGIO SI_TIMER SI_TKILL SI_USER SNAN SNANF SNANF128 SNANF32
    SNANF32X SNANF64 SNANF64X SNANL SSIZE_MAX SS_DISABLE SS_ONSTACK STA_CLK STA_CLOCKERR STA_DEL
    STA_FLL STA_FREQHOLD STA_INS STA_MODE STA_NANO STA_PLL STA_PPSERROR STA_PPSFREQ
    STA_PPSJITTER STA_PPSSIGNAL STA_PPSTIME STA_PPSWANDER STA_RONLY STA_UNSYNC STDERR_FILENO
    STDIN_FILENO STDOUT_FILENO TEMP_FAILURE_RETRY TIMER_ABSTIME TIMESPEC_TO_TIMEVAL
    TIMEVAL_TO_TIMESPEC TIME_UTC TMP_MAX TPIDR2_MAGIC TRAP_BRANCH TRAP_BRKPT TRAP_HWBKPT
    TRAP_TRACE TRAP_UNK TTY_NAME_MAX UCHAR_MAX UCHAR_WIDTH UINT16_C UINT16_MAX UINT16_WIDTH
    UINT32_C UINT32_MAX UINT32_WIDTH UINT64_C UINT64_MAX UINT64_WIDTH UINT8_C UINT8_MAX
    UINT8_WIDTH UINTMAX_C UINTMAX_MAX UINTMAX_WIDTH UINTPTR_MAX UINTPTR_WIDTH UINT_FAST16_MAX
    UINT_FAST16_WIDTH UINT_FAST32_MAX UINT_FAST32_WIDTH UINT_FAST64_MAX UINT_FAST64_WIDTH
    UINT_FAST8_MAX UINT_FAST8_WIDTH UINT_LEAST16_MAX UINT_LEAST16_WIDTH UINT_LEAST32_MAX
    UINT_LEAST32_WIDTH UINT_LEAST64_MAX UINT_LEAST64_WIDTH UINT_LEAST8_MAX UINT_LEAST8_WIDTH
    UINT_MAX UINT_WIDTH ULLONG_MAX ULLONG_WIDTH ULONG_LONG_MAX ULONG_MAX ULONG_WIDTH USHRT_MAX
    USHRT_WIDTH WCHAR_MAX WCHAR_MIN WCHAR_WIDTH WCONTINUED WEOF WEXITED WEXITSTATUS WIFCONTINUED
    WIFEXITED WIFSIGNALED WIFSTOPPED WINT_MAX WINT_MIN WINT_WIDTH WNOHANG WNOWAIT WORD_BIT
    WSTOPPED WSTOPSIG WTERMSIG WUNTRACED W_OK XATTR_LIST_MAX XATTR_NAME_MAX XATTR_SIZE_MAX X_OK
    ZA_MAGIC ZA_SIG_CONTEXT_SIZE ZA_SIG_REGS_OFFSET ZA_SIG_REGS_SIZE ZA_SIG_ZAV_OFFSET ZT_MAGIC
    ZT_SIG_CONTEXT_SIZE ZT_SIG_REGS_OFFSET ZT_SIG_REGS_SIZE ZT_SIG_REG_BYTES ZT_SIG_REG_SIZE
    alloca assert assert_perror be16toh be32toh be64toh errno htobe16 htobe32 htobe64 htole16
    htole32 htole64 iscanonical issubnormal le16toh le32toh le64toh linux math_errhandling
    offsetof pthread_cleanup_pop pthread_cleanup_pop_restore_np pthread_cleanup_push
    pthread_cleanup_push_defer_np sa_handler sa_sigaction sched_priority si_addr si_addr_lsb
    si_arch si_band si_call_addr si_fd si_int si_lower si_overrun si_pid si_pkey si_ptr
    si_status si_stime si_syscall si_timerid si_uid si_upper si_utime si_value sigcontext_struct
    sigev_notify_attributes sigev_notify_function sigmask stderr stdin stdout strdupa strndupa
    sve_vl_from_vq sve_vl_valid sve_vq_from_vl timeradd timerclear timercmp timerisset timersub
    unix
""".split()) | {
    "NDEBUG",  # the release build of a host may define it
}
# How others start that are not the same on every machine, or with every compiler, or
# are the runtime's own.
_MACRO_FAMILIES = ('HUGE_', 'M_', 'REG_', 'SVE_', 'SYS_', 'TPY_')

# The types that the generated code writes without where they are from.
_TYPES = frozenset(f"{sign}int{bits}_t" for sign in ("", "u") for bits in (8, 16, 32, 64))

# What C++ keeps for itself, and what such a name was made into.
_KEPT_SHAPE = re.compile(r"(?:py)*_[A-Z_]")


def is_kept(name: str) -> bool:
    """Whether a name means something else in C++, wherever it stands."""
    return (name in CPP_RESERVED_WORDS or name in _MACROS or name in _TYPES
            or name.startswith(_MACRO_FAMILIES))


def escape_cpp_name(name: str) -> str:
    """The C++ name for a name of the program: the same one, but `_` after what C++ or
    a macro uses itself (`errno_`), and `py` before what starts as only names of C++ may
    (`py_CACHE`, `py__x`). No other name of the program is asked about, so whoever uses
    it from outside can tell it, too; and names that differ stay different, as what
    could have been made is moved on (`errno_` -> `errno__`, `py_CACHE` -> `pypy_CACHE`).
    So no name of the program starts with `__`: those are the generated code's own.

    Not for a special method (`__next__`), whose name the runtime knows, and not for a
    name that is exported to C."""
    if _KEPT_SHAPE.match(name):
        return f"py{name}"
    return f"{name}_" if is_kept(name.rstrip("_")) else name


def type_param_cpp_name(name: str) -> str:
    """THE C++ name of a source type parameter `name`, at its declaration
    and at every reference. In the compiler's reserved `__tpy_` prefix, so
    it meets no C++ keyword or typedef, no name the printer invents
    (`S_INITIAL`, `waker`, `F_<x>`) and no base template's member; a user
    name spelled with the prefix still can
    (BUGS.md#user-name-in-type-param-cpp-namespace)."""
    return f"__tpy_tp_{name}"


def module_to_cpp_namespace(module_name: str) -> str:
    """Convert a dotted module name to a C++ namespace.

    Checks the namespace map first (for `__tpy__` "cpp_namespace" overrides),
    falls back to "tpyapp::{module_name}".
    """
    compiler = get_current_compiler()
    if compiler is not None and module_name in compiler.namespace_map:
        return compiler.namespace_map[module_name]
    return default_module_namespace(module_name)


def cpp_module_path(module_name: str) -> str:
    """A dotted module name (or a relative part of one) as a C++ namespace path. Its
    parts are names as all others; and in a namespace `std` or `tpy` that name would no
    longer mean the one that everything uses."""
    return "::".join(
        part + "_" if part.rstrip("_") in ("std", "tpy") else escape_cpp_name(part)
        for part in module_name.split("."))


def default_module_namespace(module_name: str) -> str:
    """The C++ namespace of a module without a `cpp_namespace` setting."""
    return f"tpyapp::{cpp_module_path(module_name)}"


def qualified_cpp_name(module_name: str, name: str) -> str:
    """Build an absolute-qualified C++ name for cross-module references.

    Example: ("shapes", "Circle") -> "::tpyapp::shapes::Circle"
    Example: ("shapes", "Container.Inner") -> "::tpyapp::shapes::Container::Inner"
    """
    cpp_name = "::".join(escape_cpp_name(part) for part in name.split("."))
    return f"::{module_to_cpp_namespace(module_name)}::{cpp_name}"


def module_init_cpp_name(module_name: str) -> str:
    """The function that runs the statements of a module: a name of the generated
    code, which `escape_cpp_name` gives to no name of the program."""
    return f"::{module_to_cpp_namespace(module_name)}::__tpy_init"


def qualify_native_name(name: str) -> str:
    """Force @native call-site emission to absolute global scope.

    Any non-empty name gets a leading `::` so C++ unqualified lookup can't
    bind it to a member function, enclosing-namespace symbol, or ADL hit
    before finding the intended native symbol. Idempotent: names that
    already start with `::` are left alone.

    Example: "socket" -> "::socket", "tpy::__len__" -> "::tpy::__len__",
    "::already_global" -> "::already_global".
    """
    if not name or name.startswith("::"):
        return name
    return f"::{name}"


def get_include_path(module_name: str) -> str | None:
    """Get the include path override for a module, or None for default.

    Returns None when no compilation is active (matches the previous
    empty-default-dict behavior for callers like BuildLayout's pure
    path-shape tests).
    """
    compiler = get_current_compiler()
    if compiler is None:
        return None
    return compiler.include_path_map.get(module_name)


def module_to_include_path(module_name: str) -> str:
    """Resolve include path for a module: override if set, else default from name."""
    override = get_include_path(module_name)
    if override is not None:
        return override
    parts = module_name.split('.')
    if len(parts) == 1:
        return f"{parts[0]}.hpp"
    return '/'.join(parts[:-1]) + f"/{parts[-1]}.hpp"


# A native module's init lives in a namespace TPy owns rather than the
# binding's `cpp_namespace`, which is the user's (and may be shared by
# several native modules).
NATIVE_INIT_NAMESPACE = "tpynative"
