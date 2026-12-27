import unittest

from server.fullstack_templates import generate_fullstack_files, summarise_files


class SummariseFilesTests(unittest.TestCase):
    def test_generated_project_summary(self):
        files = generate_fullstack_files("Demo", "Demo project")
        self.assertIn("index.html", files)
        self.assertEqual(summarise_files(files)["count"], len(files))

    def test_empty_input(self):
        self.assertEqual(
            summarise_files({}),
            {'count': 0, 'total_bytes': 0, 'paths': []},
        )

    def test_multiple_files_use_utf8_byte_lengths(self):
        files = {'index.html': 'Hello', '世界.txt': '你好'}
        self.assertEqual(
            summarise_files(files),
            {
                'count': 2,
                'total_bytes': len('Hello'.encode('utf-8')) + len('你好'.encode('utf-8')),
                'paths': ['index.html', '世界.txt'],
            },
        )

    def test_paths_are_sorted_and_input_is_unchanged(self):
        files = {'z.txt': 'z', 'a.txt': 'a', 'm.txt': 'm'}
        original = files.copy()
        result = summarise_files(files)
        self.assertEqual(result['paths'], ['a.txt', 'm.txt', 'z.txt'])
        self.assertEqual(files, original)


if __name__ == '__main__':
    unittest.main()
