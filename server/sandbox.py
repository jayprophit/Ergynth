"""Sandboxed filesystem and terminal primitives (POL-WP-072 / WP-071).

* Paths are confined to an explicit workspace root; traversal, absolute paths,
  null bytes and symlink escapes are refused.
* Commands are argv lists (never shell strings), restricted to an allowlist of
  binaries, run with a minimal environment, a hard timeout and an output cap.
* ``runner`` is injectable: on the server/CI it defaults to subprocess; in
  environments without process support it can be omitted (commands refused).
"""
from __future__ import annotations

import os
import shlex

MAX_READ_BYTES = 1_000_000
MAX_WRITE_BYTES = 1_000_000
MAX_OUTPUT_BYTES = 64_000
DEFAULT_ALLOWLIST = ("ls", "cat", "head", "wc", "python3", "sh", "git")


class SandboxError(PermissionError):
    pass


class WorkspaceJail:
    def __init__(self, root: str):
        if not root or not os.path.isdir(root):
            raise SandboxError("workspace root must be an existing directory")
        self.root = os.path.realpath(root)

    def _resolve(self, rel: str) -> str:
        if not isinstance(rel, str) or not rel or "\x00" in rel:
            raise SandboxError("invalid path")
        if os.path.isabs(rel):
            raise SandboxError("absolute paths are not allowed")
        p = os.path.realpath(os.path.join(self.root, rel))
        if p != self.root and not p.startswith(self.root + os.sep):
            raise SandboxError("path escapes workspace: " + rel[:200])
        return p

    def read(self, rel: str) -> dict:
        p = self._resolve(rel)
        if not os.path.isfile(p):
            raise SandboxError("not a file: " + rel[:200])
        if os.path.getsize(p) > MAX_READ_BYTES:
            raise SandboxError("file too large to read")
        with open(p, "rb") as f:
            data = f.read(MAX_READ_BYTES + 1)
        try:
            text = data.decode("utf8")
        except UnicodeDecodeError:
            raise SandboxError("file is not text")
        return {"path": os.path.relpath(p, self.root), "text": text, "bytes": len(data)}

    def write(self, rel: str, text: str) -> dict:
        if not isinstance(text, str):
            raise SandboxError("text must be a string")
        data = text.encode("utf8")
        if len(data) > MAX_WRITE_BYTES:
            raise SandboxError("content too large to write")
        p = self._resolve(rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp~"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, p)
        return {"path": os.path.relpath(p, self.root), "bytes": len(data)}

    def list(self, rel: str = ".") -> list[str]:
        p = self._resolve(rel)
        if not os.path.isdir(p):
            raise SandboxError("not a directory: " + rel[:200])
        return sorted(os.listdir(p))[:500]


def run_command(jail: WorkspaceJail, argv, timeout: float = 10.0, allowlist=DEFAULT_ALLOWLIST,
                runner=None, max_output: int = MAX_OUTPUT_BYTES) -> dict:
    """Execute an allowlisted argv inside the workspace jail. No shell, no pipes."""
    if isinstance(argv, str):
        argv = shlex.split(argv)
    if not isinstance(argv, list) or not argv or any(not isinstance(a, str) or "\x00" in a for a in argv):
        raise SandboxError("argv must be a non-empty list of strings")
    binary = os.path.basename(argv[0])
    if binary not in set(allowlist):
        raise SandboxError("command not allowed: " + binary[:60])
    if any(a in (";", "|", "&&", "||", "`") for a in argv):
        raise SandboxError("shell metacharacters are not allowed in argv")
    if timeout <= 0 or timeout > 120:
        raise SandboxError("timeout must be between 0 and 120 seconds")
    if runner is None:
        try:
            import subprocess
        except ImportError:  # pragma: no cover
            raise SandboxError("process execution is unavailable in this environment")
        try:
            cp = subprocess.run(argv, cwd=jail.root, capture_output=True, timeout=float(timeout),
                                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"},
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
                "stderr": err.decode("utf8", "replace"), "truncated": len(cp.stdout or b"") > max_output}
    res = runner(argv, jail.root, float(timeout))          # injectable transport (tests / remote)
    out = str(res.get("stdout", ""))[:max_output]
    err = str(res.get("stderr", ""))[:max_output]
    return {"argv": argv, "returncode": int(res.get("returncode", 1)), "stdout": out,
            "stderr": err, "truncated": bool(res.get("truncated", False))}
