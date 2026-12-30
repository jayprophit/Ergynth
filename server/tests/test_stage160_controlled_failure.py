import unittest

class ControlledFailure(unittest.TestCase):
    def test_injected_reversible_failure(self):
        self.assertEqual(1, 2, "STAGE160_CONTROLLED_INJECTION")

if __name__ == "__main__":
    unittest.main()
