import unittest

from aetherium_cli.utils import allowed_by_scope, domain_of, normalize_url


class UtilsTests(unittest.TestCase):
    def test_normalize_url_removes_fragment_and_tracking(self):
        url = normalize_url('HTTPS://Example.org/a//b/?utm_source=x&b=2&a=1#frag')
        self.assertEqual(url, 'https://example.org/a/b/?a=1&b=2')

    def test_domain(self):
        self.assertEqual(domain_of('https://Example.org:443/x'), 'example.org')

    def test_scope(self):
        self.assertTrue(allowed_by_scope('https://sub.example.org/x', ['example.org'], [], False, {'example.org'}))
        self.assertFalse(allowed_by_scope('https://evil.test/x', ['example.org'], [], False, {'example.org'}))


if __name__ == '__main__':
    unittest.main()
