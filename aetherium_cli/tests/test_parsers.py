import unittest

from aetherium_cli.parsers import parse_html


class ParserTests(unittest.TestCase):
    def test_parse_html_basics(self):
        html = '''<html lang="en"><head><title>Hello</title><meta name="description" content="Desc"><script type="application/ld+json">{"name":"X"}</script></head><body><h1>Hi</h1><a href="/next">Next</a> mail me test@example.org</body></html>'''
        parsed = parse_html(html, 'https://example.org/root')
        self.assertEqual(parsed.title, 'Hello')
        self.assertEqual(parsed.description, 'Desc')
        self.assertEqual(parsed.language, 'en')
        self.assertIn('https://example.org/next', parsed.links)
        self.assertIn('test@example.org', parsed.emails)
        self.assertEqual(parsed.json_ld[0]['name'], 'X')


if __name__ == '__main__':
    unittest.main()
