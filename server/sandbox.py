"""Sandboxed filesystem and terminal primitives (POL-WP-072 / WP-071).

* Paths are confined to an explicit workspace root; traversal, absolute paths,
  null bytes and symlink escapes are refused.
* Commands are argv lists (never shell strings), restricted to an allowlist of
  binaries, run with a minimal environment, a hard timeout and an output cap.
  Direct subprocess execution is a trusted diagnostic primitive, NOT OS isolation.
  The agent registry requires a separately qualified isolation backend.
* ``runner`` is injectable: on the server/CI it defaults to subprocess; in
  environments without process support it can be omitted (commands refused).
"""
from __future__ import annotations

import os
import math
import secrets
import stat

MAX_READ_BYTES = 1_000_000
MAX_WRITE_BYTES = 1_000_000
MAX_OUTPUT_BYTES = 64_000
DEFAULT_ALLOWLIST = ("ls", "cat", "head", "wc")


class SandboxError(PermissionError):
    pass


class WorkspaceJail:
    def __init__(self, root: str):
        if not root or not os.path.isdir(root):
            raise SandboxError("workspace root must be an existing directory")
        self.root = os.path.realpath(root)

    def _parts(self, rel: str) -> list[str]:
        if type(rel) is not str or not rel or "\x00" in rel or os.path.isabs(rel):
            raise SandboxError("invalid relative path")
        parts = rel.split(os.sep)
        if ".." in parts:
            raise SandboxError("parent traversal is not allowed")
        return [part for part in parts if part not in ("", ".")]

    def _directory(self, parts, *, create=False):
        # Walk descriptors rather than check a path then reopen it. Refuse
        # symlinks at every component. The root and its parents must be managed
        # by the trusted workspace provisioner, not a different tenant.
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open(self.root, flags)
        try:
            for part in parts:
                if create:
                    try:
                        os.mkdir(part, mode=0o700, dir_fd=fd)
                    except FileExistsError:
                        pass
                child = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = child
            return fd
        except BaseException:
            os.close(fd)
            raise

    def read(self, rel: str) -> dict:
        parts = self._parts(rel)
        if not parts:
            raise SandboxError("not a file")
        try:
            parent = self._directory(parts[:-1])
            try:
                fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                with os.fdopen(fd, "rb") as f:
                    info = os.fstat(f.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_READ_BYTES:
                        raise SandboxError("not a bounded private regular file")
                    data = f.read(MAX_READ_BYTES + 1)
            finally:
                os.close(parent)
            if len(data) > MAX_READ_BYTES:
                raise SandboxError("file too large to read")
            return {"path": os.path.join(*parts), "text": data.decode("utf8"), "bytes": len(data)}
        except (OSError, UnicodeError, AttributeError, NotImplementedError):
            raise SandboxError("workspace read refused") from None

    def write(self, rel: str, text: str) -> dict:
        if type(text) is not str:
            raise SandboxError("text must be a string")
        parts = self._parts(rel)
        if not parts:
            raise SandboxError("not a file")
        try:
            data = text.encode("utf8")
            if len(data) > MAX_WRITE_BYTES:
                raise SandboxError("content too large to write")
            parent = self._directory(parts[:-1], create=True)
            tmp = None
            try:
                try:
                    existing = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
                    if not stat.S_ISREG(existing.st_mode) or existing.st_nlink != 1:
                        raise SandboxError("not a private regular file")
                except FileNotFoundError:
                    pass
                name = ".ergynth-" + secrets.token_hex(16)
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
                tmp = name
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, parts[-1], src_dir_fd=parent, dst_dir_fd=parent)
                tmp = None
            finally:
                try:
                    if tmp is not None:
                        os.unlink(tmp, dir_fd=parent)
                finally:
                    os.close(parent)
            return {"path": os.path.join(*parts), "bytes": len(data)}
        except (OSError, UnicodeError, AttributeError, NotImplementedError):
            raise SandboxError("workspace write refused") from None

    def list(self, rel: str = ".") -> list[str]:
        parts = self._parts(rel)
        try:
            fd = self._directory(parts)
            try:
                return sorted(os.listdir(fd))[:500]
            finally:
                os.close(fd)
        except (OSError, AttributeError, NotImplementedError):
            raise SandboxError("workspace listing refused") from None


def run_command(jail: WorkspaceJail, argv, timeout: float = 10.0, allowlist=DEFAULT_ALLOWLIST,
                runner=None, max_output: int = MAX_OUTPUT_BYTES) -> dict:
    """Run allowlisted argv with a workspace cwd. This is not OS containment."""
    if not isinstance(argv, list) or not argv or any(not isinstance(a, str) or "\x00" in a for a in argv):
        raise SandboxError("argv must be a non-empty list of strings")
    binary = os.path.basename(argv[0])
    if argv[0] != binary or binary not in set(allowlist):
        raise SandboxError("command not allowed: " + binary[:60])
    if any(a in (";", "|", "&&", "||", "`") for a in argv):
        raise SandboxError("shell metacharacters are not allowed in argv")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0 or timeout > 120:
        raise SandboxError("timeout must be between 0 and 120 seconds")
    if type(max_output) is not int or not 0 < max_output <= MAX_OUTPUT_BYTES:
        raise SandboxError("invalid output cap")
    if runner is None:
        try:
            import subprocess
        except ImportError:  # pragma: no cover
            raise SandboxError("process execution is unavailable in this environment")
        try:
            cp = subprocess.run(argv, cwd=jail.root, capture_output=True, timeout=float(timeout),
                                env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                                shell=False)
        except subprocess.TimeoutExpired:
            raise SandboxError("command timed out after %.1fs" % timeout)
        except FileNotFoundError:
            raise SandboxError("command not found: " + binary)
        except OSError as exc:               # e.g. iOS: processes are not supported
            raise SandboxError("process execution is unavailable in this environment (errno %s)" % getattr(exc, "errno", "?"))
        out = (cp.stdout or b"")[:max_output]
        err = (cp.stderr or b"")[:max_output]
        return {"argv": argv, "returncode": cp.returncode, "stdout": out.decode("utf8", "replace"),
                "stderr": err.decode("utf8", "replace"), "truncated": len(cp.stdout or b"") > max_output or len(cp.stderr or b"") > max_output}
    res = runner(argv, jail.root, float(timeout))          # injectable transport (tests / remote)
    raw_out = str(res.get("stdout", ""))
    raw_err = str(res.get("stderr", ""))
    out = raw_out[:max_output]
    err = raw_err[:max_output]
    return {"argv": argv, "returncode": int(res.get("returncode", 1)), "stdout": out,
            "stderr": err, "truncated": bool(res.get("truncated", False)) or len(raw_out) > max_output or len(raw_err) > max_output}
