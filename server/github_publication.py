"""Native GitHub publication adapter for Ergynth's trusted self-development contracts.

Only environment references are accepted/used for credentials. Credential values are
never returned, logged, placed in evidence or included in error messages.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from urllib.parse import quote

from server import self_development as sd


class GitHubError(sd.PublicationError):
    pass


def _safe_message(payload, status):
    if isinstance(payload, dict):
        msg = payload.get("message")
        if isinstance(msg, str) and msg:
            return "GitHub API HTTP %s: %s" % (status, msg[:200])
    return "GitHub API HTTP %s" % status


class GitHubClient:
    """Minimal fail-closed GitHub REST client. A custom transport can be injected for tests."""

    def __init__(self, token: str, *, transport=None, api_base: str = "https://api.github.com", timeout: float = 30.0):
        if not isinstance(token, str) or not token.strip():
            raise GitHubError("GitHub token is not available")
        self._token = token.strip()
        self._transport = transport or self._http_transport
        self._api_base = api_base.rstrip("/")
        self._timeout = timeout
        self._max_pages = 20

    @classmethod
    def from_env(cls, *, transport=None, env=None, names=("GITHUB_TOKEN", "GH_TOKEN")):
        env = os.environ if env is None else env
        for name in names:
            value = env.get(name)
            if isinstance(value, str) and value.strip():
                return cls(value, transport=transport)
        raise GitHubError("no GitHub credential environment reference is present")

    def _http_transport(self, method, path, body=None, headers=None):
        data = None if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        req = urllib.request.Request(self._api_base + path, data=data, method=method)
        req.add_header("Authorization", "Bearer " + self._token)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "ergynth-autonomous-publication")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                raw = resp.read()
                return resp.status, dict(resp.headers), json.loads(raw.decode("utf-8")) if raw else None
        except urllib.error.HTTPError as exc:
            raw = b""
            try:
                raw = exc.read()
            except Exception:
                pass
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else None
            except Exception:
                payload = None
            return exc.code, {}, payload
        except Exception as exc:
            raise GitHubError("GitHub transport failure: " + type(exc).__name__) from None

    def request(self, method, path, body=None, *, allow=(200, 201, 204)):
        try:
            status, _headers, payload = self._transport(method, path, body, None)
        except GitHubError:
            raise
        except Exception as exc:
            raise GitHubError("GitHub transport failure: " + type(exc).__name__) from None
        if status not in allow:
            raise GitHubError(_safe_message(payload, status))
        return status, payload

    # -- adapter contract -------------------------------------------------
    def verify_repository(self, repository, base_commit):
        if not isinstance(repository, str) or repository.count("/") != 1:
            return False
        try:
            _s, repo = self.request("GET", "/repos/" + quote(repository, safe="/"))
            if not isinstance(repo, dict) or repo.get("full_name") != repository:
                return False
            if repo.get("archived") is True:
                return False
            _s, commit = self.request("GET", "/repos/" + quote(repository, safe="/") + "/commits/" + quote(base_commit, safe=""))
            return isinstance(commit, dict) and commit.get("sha") == base_commit
        except GitHubError:
            return False

    def get_head(self, repository, branch="main"):
        _s, ref = self.request("GET", "/repos/" + quote(repository, safe="/") + "/git/ref/heads/" + quote(branch, safe="/"))
        sha = (((ref or {}).get("object") or {}).get("sha")) if isinstance(ref, dict) else None
        if not isinstance(sha, str) or not sha:
            raise GitHubError("branch head response missing sha")
        return sha

    def get_branch_head(self, repository, branch):
        return self.get_head(repository, branch)

    def create_branch(self, repository, branch, base_commit):
        repo = quote(repository, safe="/")
        try:
            self.get_head(repository, branch)
            return False  # existing branch must never be overwritten/reset
        except GitHubError as exc:
            if "HTTP 404" not in str(exc) and "HTTP 409" not in str(exc):
                raise
        self.request("POST", "/repos/" + repo + "/git/refs", {"ref": "refs/heads/" + branch, "sha": base_commit})
        return self.get_head(repository, branch) == base_commit

    def _git_blob(self, repository, data):
        repo = quote(repository, safe="/")
        _s, blob = self.request("POST", "/repos/" + repo + "/git/blobs",
                                {"content": base64.b64encode(data).decode("ascii"), "encoding": "base64"})
        sha = blob.get("sha") if isinstance(blob, dict) else None
        if not isinstance(sha, str) or not sha:
            raise GitHubError("blob creation returned no sha")
        return sha

    def commit_files(self, repository, branch, staged, message):
        if not staged or not isinstance(message, str) or not message.strip():
            raise GitHubError("staged files and commit message are required")
        repo = quote(repository, safe="/")
        parent = self.get_head(repository, branch)
        _s, commit = self.request("GET", "/repos/" + repo + "/git/commits/" + quote(parent, safe=""))
        base_tree = (((commit or {}).get("tree") or {}).get("sha")) if isinstance(commit, dict) else None
        if not isinstance(base_tree, str) or not base_tree:
            raise GitHubError("base commit tree missing")
        entries = []
        for path in sorted(staged):
            if not isinstance(path, str) or not path or path.startswith("/") or ".." in path.split("/"):
                raise GitHubError("invalid staged path")
            data = staged[path]
            if data is None:
                entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})
                continue
            if not isinstance(data, (bytes, bytearray)):
                raise GitHubError("staged content must be bytes")
            entries.append({"path": path, "mode": "100644", "type": "blob", "sha": self._git_blob(repository, bytes(data))})
        _s, tree = self.request("POST", "/repos/" + repo + "/git/trees",
                                {"base_tree": base_tree, "tree": entries})
        tree_sha = tree.get("sha") if isinstance(tree, dict) else None
        if not isinstance(tree_sha, str) or not tree_sha:
            raise GitHubError("tree creation returned no sha")
        _s, new_commit = self.request("POST", "/repos/" + repo + "/git/commits",
                                      {"message": message, "tree": tree_sha, "parents": [parent]})
        sha = new_commit.get("sha") if isinstance(new_commit, dict) else None
        if not isinstance(sha, str) or not sha:
            raise GitHubError("commit creation returned no sha")
        self.request("PATCH", "/repos/" + repo + "/git/refs/heads/" + quote(branch, safe="/"),
                     {"sha": sha, "force": False})
        if self.get_head(repository, branch) != sha:
            raise GitHubError("branch ref did not advance to created commit")
        return {"sha": sha, "tree": tree_sha, "parent": parent}

    def get_remote_tree_manifest(self, repository, commit_sha):
        repo = quote(repository, safe="/")
        _s, commit = self.request("GET", "/repos/" + repo + "/git/commits/" + quote(commit_sha, safe=""))
        tree_sha = (((commit or {}).get("tree") or {}).get("sha")) if isinstance(commit, dict) else None
        if not isinstance(tree_sha, str) or not tree_sha:
            raise GitHubError("commit tree missing")
        _s, tree = self.request("GET", "/repos/" + repo + "/git/trees/" + quote(tree_sha, safe="") + "?recursive=1")
        raw = tree.get("tree") if isinstance(tree, dict) else None
        if not isinstance(raw, list) or (isinstance(tree, dict) and tree.get("truncated") is True):
            raise GitHubError("remote tree unavailable or truncated")
        out = {}
        for item in raw:
            if not isinstance(item, dict) or item.get("type") != "blob":
                continue
            path = item.get("path")
            sha = item.get("sha")
            if not isinstance(path, str) or not isinstance(sha, str):
                raise GitHubError("remote tree entry invalid")
            out[path] = {"sha": sha, "digest_format": "git_blob_sha256",
                         "bytes": item.get("size"), "mode": item.get("mode", "100644")}
        return out

    def open_pull_request(self, repository, head, base, title, body):
        _s, pr = self.request("POST", "/repos/" + quote(repository, safe="/") + "/pulls",
                              {"head": head, "base": base, "title": title, "body": body})
        number = pr.get("number") if isinstance(pr, dict) else None
        if not isinstance(number, int):
            raise GitHubError("pull request creation returned no number")
        return {"number": number, "sha": (((pr.get("head") or {}).get("sha")) if isinstance(pr, dict) else None)}

    def get_pull_request(self, repository, number):
        _s, pr = self.request("GET", "/repos/" + quote(repository, safe="/") + "/pulls/" + str(int(number)))
        if not isinstance(pr, dict):
            raise GitHubError("pull request response invalid")
        return {"number": pr.get("number"), "state": pr.get("state"),
                "head": {"ref": (pr.get("head") or {}).get("ref"), "sha": (pr.get("head") or {}).get("sha")},
                "base": {"ref": (pr.get("base") or {}).get("ref"), "sha": (pr.get("base") or {}).get("sha")},
                "merged": bool(pr.get("merged")), "merge_commit_sha": pr.get("merge_commit_sha")}

    def get_pr_head(self, repository, number):
        return self.get_pull_request(repository, number)["head"]["sha"]

    def get_checks(self, repository, commit_sha):
        repo = quote(repository, safe="/")
        checks = []
        pages = 0
        page = 1
        total = None
        while pages < self._max_pages:
            _s, payload = self.request("GET", "/repos/" + repo + "/commits/" + quote(commit_sha, safe="") +
                                       "/check-runs?per_page=100&page=" + str(page))
            if not isinstance(payload, dict) or not isinstance(payload.get("check_runs"), list):
                raise GitHubError("check-runs response invalid")
            if isinstance(payload.get("total_count"), int):
                total = payload["total_count"]
            batch = payload["check_runs"]
            for run in batch:
                if not isinstance(run, dict):
                    raise GitHubError("check run invalid")
                app = run.get("app") if isinstance(run.get("app"), dict) else {}
                checks.append({
                    "name": run.get("name"), "status": run.get("status"), "conclusion": run.get("conclusion"),
                    "head_sha": run.get("head_sha"), "repository": repository,
                    "issuer": app.get("slug") or None, "id": run.get("id"), "source": "check_run",
                })
            pages += 1
            if not batch or len(batch) < 100:
                break
            page += 1
        pending = any(c.get("status") != "completed" for c in checks)
        if total is not None and len(checks) < total:
            pending = True
        if page >= self._max_pages and len(checks) < (total or 0):
            raise GitHubError("check-runs pagination limit reached")
        return {"schema": "ergynth.checks/v1", "repository": repository, "head_sha": commit_sha,
                "checks": checks, "pending": pending, "total_count": total if total is not None else len(checks)}

    def get_required_checks(self, repository, target_branch="main"):
        _s, payload = self.request("GET", "/repos/" + quote(repository, safe="/") + "/branches/" +
                                   quote(target_branch, safe="") + "/protection/required_status_checks")
        if not isinstance(payload, dict):
            raise GitHubError("required status checks response invalid")
        names = []
        for c in payload.get("checks") or []:
            if isinstance(c, dict) and isinstance(c.get("context"), str):
                names.append(c["context"])
        for name in payload.get("contexts") or []:
            if isinstance(name, str):
                names.append(name)
        seen = set()
        out = []
        for name in names:
            if name not in seen:
                seen.add(name); out.append(name)
        if not out:
            raise GitHubError("no required status checks configured")
        return out

    def merge_pull_request(self, repository, number, sha):
        try:
            _s, payload = self.request("PUT", "/repos/" + quote(repository, safe="/") + "/pulls/" +
                                       str(int(number)) + "/merge", {"sha": sha, "merge_method": "merge"},
                                       allow=(200,))
        except GitHubError:
            return {"merged": False, "sha": None}
        if not isinstance(payload, dict) or payload.get("merged") is not True:
            return {"merged": False, "sha": None}
        merge_sha = payload.get("sha")
        if not isinstance(merge_sha, str) or not merge_sha:
            return {"merged": False, "sha": None}
        return {"merged": True, "sha": merge_sha}


class GitHubPublicationAdapter:
    """Adapter object satisfying server.self_development.publish_changeset/merge_if_green."""

    def __init__(self, client: GitHubClient):
        if not isinstance(client, GitHubClient):
            raise GitHubError("GitHubClient is required")
        self.client = client

    def verify_repository(self, repository, base_commit):
        return self.client.verify_repository(repository, base_commit)

    def get_head(self, repository, branch="main"):
        return self.client.get_head(repository, branch)

    def create_branch(self, repository, branch, base_commit):
        return self.client.create_branch(repository, branch, base_commit)

    def commit_files(self, repository, branch, staged, message):
        return self.client.commit_files(repository, branch, staged, message)

    def get_branch_head(self, repository, branch):
        return self.client.get_branch_head(repository, branch)

    def get_remote_tree_manifest(self, repository, commit_sha):
        return self.client.get_remote_tree_manifest(repository, commit_sha)

    def open_pull_request(self, repository, head, base, title, body):
        return self.client.open_pull_request(repository, head, base, title, body)

    def get_pull_request(self, repository, number):
        return self.client.get_pull_request(repository, number)

    def get_pr_head(self, repository, number):
        return self.client.get_pr_head(repository, number)

    def get_checks(self, repository, commit_sha):
        return self.client.get_checks(repository, commit_sha)

    def get_required_checks(self, repository, target_branch="main"):
        return self.client.get_required_checks(repository, target_branch)

    def merge_pull_request(self, repository, number, sha):
        return self.client.merge_pull_request(repository, number, sha)
