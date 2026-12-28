"""Linux verifier boundary. Trust the service interpreter, system libraries,
kernel and procfs. Never share ptrace or credential access with build workers.
Seals protect bytes even from concurrent writes by the same uid. They cannot
protect against control of the verifier process itself. No disk fallback.
"""
import contextlib
import hashlib
import os
import stat
import sys
from pathlib import Path


@contextlib.contextmanager
def regular(path, limit, *, executable=False):
    # Walk every component using an already-open parent, never following links.
    path = Path(path)
    if not path.name or ".." in path.parts:
        raise ValueError("unsafe path")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with contextlib.ExitStack() as stack:
        parent = None
        for part in path.parts[:-1]:
            parent = os.open(part, flags | os.O_DIRECTORY, dir_fd=parent)
            stack.callback(os.close, parent)
        fd = os.open(path.name, flags, dir_fd=parent)
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("unsafe or oversized input")
        if executable and not info.st_mode & 0o111:
            raise ValueError("missing executable permissions")
        with os.fdopen(fd, "rb", closefd=False) as source:
            yield source


def read_subject(path, limit):
    with regular(path, limit) as source:
        raw = source.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("subject exceeds size bound")
    return raw


@contextlib.contextmanager
def sealed(source, limit, expected, *, executable=False):
    import fcntl
    flags = os.MFD_ALLOW_SEALING | os.MFD_CLOEXEC
    fd = os.memfd_create("erg-gh" if executable else "erg-subject", flags)
    try:
        total = 0
        for chunk in iter(lambda: source.read(65536), b""):
            total += len(chunk)
            if total > limit or os.write(fd, chunk) != len(chunk):
                raise ValueError("invalid snapshot length")
        os.fchmod(fd, 0o500 if executable else 0o400)
        # Linux UAPI linux/fcntl.h, including builds omitting Python constants.
        seals = 0x0f  # WRITE | GROW | SHRINK | SEAL
        fcntl.fcntl(fd, getattr(fcntl, "F_ADD_SEALS", 1033), seals)
        if fcntl.fcntl(fd, getattr(fcntl, "F_GET_SEALS", 1034)) & seals != seals:
            raise ValueError("snapshot seals missing")
        # Hash after sealing, from the very descriptor passed to gh.
        if os.fstat(fd).st_size != total:
            raise ValueError("snapshot size changed")
        digest = hashlib.sha256()
        offset = 0
        while offset < total:
            block = os.pread(fd, 65536, offset)
            if not block:
                raise ValueError("short snapshot")
            digest.update(block)
            offset += len(block)
        if digest.hexdigest() != expected:
            raise ValueError("snapshot digest mismatch")
        os.lseek(fd, 0, os.SEEK_SET)
        yield fd
    finally:
        os.close(fd)


# Run in a fresh interpreter (no threaded preexec_fn). Allow Go threads but
# forbid child processes, including paths that could create new sessions.
# clone3 returns ENOSYS so libc may retry the inspectable clone syscall.
_LAUNCH = """
import ctypes as c, errno, os, sys
lib = c.CDLL("libseccomp.so.2")
lib.seccomp_init.restype = c.c_void_p
ctx = c.c_void_p(lib.seccomp_init(0x7fff0000))
if not ctx: sys.exit(125)
class Arg(c.Structure):
    _fields_ = [('index', c.c_uint), ('op', c.c_int),
                ('mask', c.c_uint64), ('value', c.c_uint64)]
lib.seccomp_rule_add_array.argtypes = [c.c_void_p,c.c_uint,c.c_int,c.c_uint,c.POINTER(Arg)]
for name in (b'fork', b'vfork', b'clone', b'clone3', b'setsid', b'setpgid'):
    nr = lib.seccomp_syscall_resolve_name(name)
    if nr == -1: sys.exit(125)
    cmp = Arg(0, 7, 0x10000, 0) if name == b'clone' else None
    action = 0x50000 | (errno.ENOSYS if name == b'clone3' else errno.EPERM)
    if lib.seccomp_rule_add_array(ctx, action, nr, int(cmp is not None),
                                   c.byref(cmp) if cmp is not None else None):
        sys.exit(125)
if lib.seccomp_load(ctx): sys.exit(125)
os.execv(sys.argv[1], sys.argv[1:])
"""


def guarded(argv):
    return [sys.executable, "-I", "-S", "-c", _LAUNCH, *argv]
