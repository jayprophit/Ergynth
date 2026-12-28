import hashlib, json, os, tempfile, time, unittest
from server import github_publication as gp, self_development as sd


def git_sha(data):
    return hashlib.sha256(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


class FakeGitHub:
    def __init__(self):
        self.calls = []; self.repos = {"jayprophit/Ergynth": {"full_name": "jayprophit/Ergynth"}}
        self.refs = {}; self.commits = {}; self.trees = {}; self.blobs = {}; self.prs = {}; self.checks = {}
        self.required = ["backend tests"]; self.next = 1; self.merge_fails = False
        self._seed("main", {"README.md": ("100644", b"base\n")}, "basecommit")
    def _id(self, p="obj"):
        v = "%s%04d" % (p, self.next); self.next += 1; return v
    def _tree(self, flat):
        sha = self._id("tree"); self.trees[sha] = dict(flat); return sha
    def _seed(self, branch, files, commit=None):
        flat = {}
        for path, (mode, data) in files.items():
            b = git_sha(data); self.blobs[b] = (data, len(data))
            flat[path] = {"mode": mode, "sha": b, "size": len(data)}
        t = self._tree(flat); c = commit or self._id("commit"); self.commits[c] = {"tree": t, "files": flat}
        self.refs["jayprophit/Ergynth:refs/heads/" + branch] = c; return c
    def __call__(self, method, path, body=None, headers=None):
        self.calls.append((method, path)); parts = path.split("?"); p = parts[0]; q = parts[1] if len(parts) > 1 else ""
        repo = "jayprophit/Ergynth"
        def ok(payload=None, status=200): return status, {}, payload
        if method == "GET" and p == "/repos/" + repo: return ok(self.repos[repo])
        if method == "GET" and p.startswith("/repos/" + repo + "/commits/") and not p.endswith("/check-runs"):
            sha = p.rsplit("/", 1)[1]
            if sha in self.commits: return ok({"sha": sha, "commit": {"tree": {"sha": self.commits[sha]["tree"]}}})
            if sha == "basecommit": return ok({"sha": sha})
            return ok({"message": "Not Found"}, 404)
        if p.startswith("/repos/" + repo + "/git/ref/heads/"):
            br = p.split("/git/ref/heads/", 1)[1]
            c = self.refs.get(repo + ":refs/heads/" + br)
            return ok({"object": {"sha": c}}) if c else ok({"message": "Not Found"}, 404)
        if method == "POST" and p == "/repos/" + repo + "/git/refs":
            key = repo + ":" + body["ref"]
            if key in self.refs: return ok({"message": "Reference already exists"}, 422)
            if body["sha"] not in self.commits and body["sha"] != "basecommit": return ok({"message": "Not Found"}, 422)
            self.refs[key] = body["sha"]; return ok({"ref": body["ref"], "object": {"sha": body["sha"]}}, 201)
        if method == "GET" and "/git/commits/" in p:
            sha = p.rsplit("/", 1)[1]
            if sha not in self.commits: return ok({"message": "Not Found"}, 404)
            return ok({"sha": sha, "tree": {"sha": self.commits[sha]["tree"]}})
        if method == "GET" and "/git/trees/" in p:
            t = p.rsplit("/", 1)[1]; flat = self.trees.get(t)
            if flat is None: return ok({"message": "Not Found"}, 404)
            entries = [{"path": path, "mode": m["mode"], "type": "blob", "sha": m["sha"], "size": m["size"]} for path, m in sorted(flat.items())]
            return ok({"sha": t, "tree": entries, "truncated": False})
        if method == "POST" and p == "/repos/" + repo + "/git/blobs":
            data = __import__("base64").b64decode(body["content"]); b = git_sha(data); self.blobs[b] = (data, len(data)); return ok({"sha": b}, 201)
        if method == "POST" and p == "/repos/" + repo + "/git/trees":
            flat = dict(self.trees.get(body.get("base_tree"), {}))
            for it in body["tree"]:
                if it.get("sha") is None: flat.pop(it["path"], None)
                else: flat[it["path"]] = {"mode": it["mode"], "sha": it["sha"], "size": self.blobs[it["sha"]][1]}
            return ok({"sha": self._tree(flat)}, 201)
        if method == "POST" and p == "/repos/" + repo + "/git/commits":
            parent = body["parents"][0]; flat = dict(self.trees[body["tree"]]); c = self._id("commit")
            self.commits[c] = {"tree": body["tree"], "files": flat, "parents": [parent], "message": body["message"]}
            return ok({"sha": c, "tree": {"sha": body["tree"]}}, 201)
        if method == "PATCH" and "/git/refs/heads/" in p:
            br = p.split("/git/refs/heads/", 1)[1]; key = repo + ":refs/heads/" + br
            if body.get("force") or key not in self.refs: return ok({"message": "non-fast-forward"}, 422)
            self.refs[key] = body["sha"]; return ok({"object": {"sha": body["sha"]}})
        if method == "POST" and p == "/repos/" + repo + "/pulls":
            head = self.refs[repo + ":refs/heads/" + body["head"]]; n = len(self.prs) + 1
            self.prs[n] = {"number": n, "state": "open", "head": {"ref": body["head"], "sha": head},
                           "base": {"ref": body["base"], "sha": self.refs[repo + ":refs/heads/" + body["base"]]}}
            return ok(self.prs[n], 201)
        if method == "GET" and "/pulls/" in p:
            n = int(p.rsplit("/", 1)[1]); pr = self.prs.get(n)
            return ok(pr) if pr else ok({"message": "Not Found"}, 404)
        if method == "PUT" and p.endswith("/merge"):
            n = int(p.split("/pulls/")[1].split("/")[0]); pr = self.prs.get(n)
            if self.merge_fails or not pr or pr["head"]["sha"] != body["sha"]: return ok({"message": "not mergeable"}, 405)
            m = self._id("merge"); self.commits[m] = self.commits[pr["head"]["sha"]]
            self.refs[repo + ":refs/heads/" + pr["base"]["ref"]] = m; pr.update(merged=True, merge_commit_sha=m, state="closed")
            return ok({"merged": True, "sha": m})
        if method == "GET" and p.endswith("/check-runs"):
            sha = p.split("/commits/")[1].split("/")[0]
            runs = self.checks.get(sha, [])
            page = int(q.split("&page=")[1]) if "page=" in q else 1
            if page > 1: return ok({"total_count": len(runs), "check_runs": []})
            return ok({"total_count": len(runs), "check_runs": runs})
        if method == "GET" and p.endswith("/protection/required_status_checks"):
            if self.required is None: return ok({"message": "Branch not protected"}, 404)
            return ok({"contexts": list(self.required), "checks": [{"context": x} for x in self.required]})
        return ok({"message": "unhandled " + method + " " + p}, 404)


def ready_checks(fake, sha, names=None):
    names = names or ["backend tests"]
    fake.checks[sha] = [{"name": n, "status": "completed", "conclusion": "success", "head_sha": sha,
                         "app": {"slug": "github-actions"}} for n in names]


class GitHubPublicationTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGitHub(); self.client = gp.GitHubClient("dummy-secret", transport=self.fake)
        self.adapter = gp.GitHubPublicationAdapter(self.client); self.repo = "jayprophit/Ergynth"

    def test_verify_repository_base_and_archived(self):
        self.assertTrue(self.adapter.verify_repository(self.repo, "basecommit"))
        self.assertFalse(self.adapter.verify_repository(self.repo, "missing"))
        self.fake.repos[self.repo]["archived"] = True
        self.assertFalse(self.adapter.verify_repository(self.repo, "basecommit"))

    def test_create_branch_never_overwrites_existing(self):
        self.assertTrue(self.adapter.create_branch(self.repo, "stage113/test", "basecommit"))
        self.assertFalse(self.adapter.create_branch(self.repo, "stage113/test", "basecommit"))
        self.assertEqual(self.adapter.get_branch_head(self.repo, "stage113/test"), "basecommit")

    def test_commit_files_adds_modifies_deletes_and_remote_tree(self):
        self.assertTrue(self.adapter.create_branch(self.repo, "b1", "basecommit"))
        before = self.adapter.get_branch_head(self.repo, "b1")
        res = self.adapter.commit_files(self.repo, "b1", {"new.txt": b"hello\n", "README.md": None}, "test commit")
        self.assertNotEqual(res["sha"], before)
        self.assertEqual(self.adapter.get_branch_head(self.repo, "b1"), res["sha"])
        manifest = self.adapter.get_remote_tree_manifest(self.repo, res["sha"])
        self.assertEqual(list(manifest), ["new.txt"])
        self.assertEqual(manifest["new.txt"]["sha"], git_sha(b"hello\n"))

    def test_checks_and_required_checks_classification(self):
        self.assertEqual(self.adapter.get_required_checks(self.repo, "main"), ["backend tests"])
        ready_checks(self.fake, "abc")
        c = self.adapter.get_checks(self.repo, "abc")
        self.assertFalse(c["pending"]); self.assertEqual(c["checks"][0]["issuer"], "github-actions")
        self.fake.checks["abc"][0]["status"] = "in_progress"
        self.assertTrue(self.adapter.get_checks(self.repo, "abc")["pending"])
        self.fake.required = None
        with self.assertRaises(gp.GitHubError): self.adapter.get_required_checks(self.repo, "main")

    def test_publish_changeset_and_merge_if_green_end_to_end(self):
        td = tempfile.TemporaryDirectory(); ws = td.name
        with open(os.path.join(ws, "README.md"), "wb") as f: f.write(b"base\n")
        base = sd.snapshot_manifest(ws)
        with open(os.path.join(ws, "new.txt"), "wb") as f: f.write(b"hello\n")
        cs = sd.compute_changes(base, ws)
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        evidence = sd.build_test_evidence(repository=self.repo, base_commit="basecommit", changeset=cs,
            environment="stage113-test", commands=["python -m unittest"], exit_codes=[0], tests_run=5,
            runner_id="trusted-1", attempt_id="attempt-1", started_at=now, finished_at=now)
        out = sd.publish_changeset(self.adapter, repository=self.repo, base_commit="basecommit",
            branch="stage113/e2e", manifest=base, workspace_root=ws, changeset=cs,
            title="Stage 113 test", body="body", expected_tests=[evidence], trusted_runner_ids=["trusted-1"],
            current_attempt_id="attempt-1")
        self.assertEqual(out["status"], "pr_opened_checks_pending")
        ready_checks(self.fake, out["commit"])
        merged = sd.merge_if_green(self.adapter, self.repo, out["pull_request"],
            policy={"require_issuer": True, "trusted_issuers": ["github-actions"]})
        self.assertTrue(merged["merged"])
        self.assertNotEqual(self.adapter.get_head(self.repo, "main"), "basecommit")
        td.cleanup()

    def test_merge_refuses_pending_missing_or_failed_checks(self):
        sha = "s1"; pr = {"number": 1, "sha": sha, "base": {"sha": "basecommit"}}
        self.fake.refs[self.repo + ":refs/heads/main"] = "basecommit"
        self.fake.prs[1] = {"number": 1, "state": "open", "head": {"ref": "b", "sha": sha}, "base": {"ref": "main", "sha": "basecommit"}}
        ready_checks(self.fake, sha); self.fake.checks[sha][0]["status"] = "queued"
        self.assertEqual(sd.merge_if_green(self.adapter, self.repo, pr)["reason"], "checks_pending")
        ready_checks(self.fake, sha); self.fake.checks[sha] = []
        self.assertEqual(sd.merge_if_green(self.adapter, self.repo, pr)["reason"], "required_checks_not_green")
        ready_checks(self.fake, sha); self.fake.checks[sha][0]["conclusion"] = "failure"
        self.assertEqual(sd.merge_if_green(self.adapter, self.repo, pr)["reason"], "required_checks_not_green")
        ready_checks(self.fake, sha); self.fake.checks[sha][0]["head_sha"] = "other"
        self.assertEqual(sd.merge_if_green(self.adapter, self.repo, pr)["reason"], "required_checks_not_green")

    def test_secret_is_not_leaked_in_errors_or_derived_from_env_reference(self):
        with self.assertRaises(gp.GitHubError): gp.GitHubClient.from_env(env={})
        c = gp.GitHubClient.from_env(env={"GH_TOKEN": "literal-secret"})
        self.assertNotIn("literal-secret", repr(c)); self.assertNotIn("literal-secret", str(c))
        def boom(method, path, body=None, headers=None): raise RuntimeError("leak literal-secret here")
        c2 = gp.GitHubClient("literal-secret", transport=boom)
        with self.assertRaises(gp.GitHubError) as ctx: c2.get_head(self.repo, "main")
        self.assertNotIn("literal-secret", str(ctx.exception))


if __name__ == "__main__": unittest.main()
