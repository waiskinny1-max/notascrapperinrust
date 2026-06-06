"""Small local fixture server for manual tests.

Run:
  python scripts/local_fixture_server.py
Then use http://127.0.0.1:8765 as a seed.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer

PAGES = {
    "/": "<html><head><title>Home</title><meta name='description' content='Fixture home'></head><body><h1>Knowledge fixture</h1><a href='/about'>About</a><a href='/data'>Data</a></body></html>",
    "/about": "<html><head><title>About</title></head><body><p>This fixture tests a compliant crawler.</p></body></html>",
    "/data": "<html><head><title>Data</title><script type='application/ld+json'>{\"@type\":\"Dataset\",\"name\":\"Fixture dataset\"}</script></head><body><p>Data extraction page with keyword research.</p></body></html>",
    "/robots.txt": "User-agent: *\nAllow: /\nSitemap: http://127.0.0.1:8765/sitemap.xml\n",
    "/sitemap.xml": "<?xml version='1.0' encoding='UTF-8'?><urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'><url><loc>http://127.0.0.1:8765/</loc></url><url><loc>http://127.0.0.1:8765/about</loc></url><url><loc>http://127.0.0.1:8765/data</loc></url></urlset>",
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGES.get(self.path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        content_type = "application/xml" if self.path.endswith(".xml") else "text/plain" if self.path.endswith(".txt") else "text/html"
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    server = HTTPServer(("127.0.0.1", 8765), Handler)
    print("Fixture server listening on http://127.0.0.1:8765")
    server.serve_forever()
