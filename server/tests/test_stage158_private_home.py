import os, stat, unittest
from server import attestation_verifier as av


class PrivateGhHomeTests(unittest.TestCase):
    def test_home_is_private_existing_and_removed_after_success(self):
        with av._private_gh_home() as home:
            self.assertTrue(os.path.isdir(home))
            self.assertEqual(stat.S_IMODE(os.stat(home).st_mode), 0o700)
            self.assertNotEqual(home, "/nonexistent")
            marker = os.path.join(home, "marker")
            with open(marker, "w") as f:
                f.write("private")
        self.assertFalse(os.path.exists(home))

    def test_home_removed_when_body_raises(self):
        captured = {}
        with self.assertRaises(RuntimeError):
            with av._private_gh_home() as home:
                captured["home"] = home
                with open(os.path.join(home, "marker"), "w") as f:
                    f.write("failure-path")
                raise RuntimeError("verification failure")
        self.assertFalse(os.path.exists(captured["home"]))

    def test_concurrent_invocations_get_distinct_private_homes(self):
        with av._private_gh_home() as a:
            with av._private_gh_home() as b:
                self.assertNotEqual(a, b)
                self.assertEqual(stat.S_IMODE(os.stat(a).st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(os.stat(b).st_mode), 0o700)
                self.assertTrue(os.path.isdir(a) and os.path.isdir(b))
            self.assertFalse(os.path.exists(b))
            self.assertTrue(os.path.isdir(a))
        self.assertFalse(os.path.exists(a))


if __name__ == "__main__":
    unittest.main()
