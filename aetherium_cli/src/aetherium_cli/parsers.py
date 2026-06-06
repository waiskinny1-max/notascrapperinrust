from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

from .utils import normalize_url

SKIP_TEXT_TAGS = {"script", "style", "noscript", "template", "svg"}
BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "br", "div", "dl", "fieldset", "figcaption",
    "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li",
    "main", "nav", "ol", "p", "pre", "section", "table", "td", "th", "tr", "ul",
}
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s\]>)\"'}]+", re.IGNORECASE)


@dataclass(slots=True)
class ParsedHTML:
    title: str | None = None
    description: str | None = None
    language: str | None = None
    canonical_url: str | None = None
    text: str = ""
    links: list[str] = field(default_factory=list)
    json_ld: list[dict[str, Any]] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    detected_urls: list[str] = field(default_factory=list)


class HTMLDocumentParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.result = ParsedHTML()
        self._tag_stack: list[str] = []
        self._text_parts: list[str] = []
        self._in_title = False
        self._title_parts: list[str] = []
        self._in_json_ld = False
        self._json_ld_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs_dict = {k.lower(): (v or "") for k, v in attrs}
        self._tag_stack.append(tag)

        if tag == "html" and attrs_dict.get("lang"):
            self.result.language = attrs_dict["lang"].strip()
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            name = attrs_dict.get("name", "").lower()
            prop = attrs_dict.get("property", "").lower()
            content = attrs_dict.get("content", "").strip()
            if content and (name == "description" or prop == "og:description") and not self.result.description:
                self.result.description = html.unescape(content)
        elif tag == "link":
            rel = attrs_dict.get("rel", "").lower()
            href = attrs_dict.get("href", "").strip()
            if "canonical" in rel and href:
                self.result.canonical_url = normalize_url(href, self.base_url)
        elif tag in {"a", "area"}:
            href = attrs_dict.get("href", "").strip()
            if href:
                try:
                    self.result.links.append(normalize_url(href, self.base_url))
                except Exception:
                    pass
        elif tag == "script":
            script_type = attrs_dict.get("type", "").lower().strip()
            if script_type == "application/ld+json":
                self._in_json_ld = True
                self._json_ld_parts = []

        if tag in BLOCK_TAGS:
            self._text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
            title = " ".join("".join(self._title_parts).split())
            self.result.title = html.unescape(title) if title else None
        elif tag == "script" and self._in_json_ld:
            raw = "".join(self._json_ld_parts).strip()
            if raw:
                for item in _parse_json_ld(raw):
                    self.result.json_ld.append(item)
            self._in_json_ld = False
            self._json_ld_parts = []

        if tag in BLOCK_TAGS:
            self._text_parts.append("\n")
        if self._tag_stack:
            try:
                last_index = len(self._tag_stack) - 1 - self._tag_stack[::-1].index(tag)
                del self._tag_stack[last_index:]
            except ValueError:
                pass

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        if self._in_json_ld:
            self._json_ld_parts.append(data)
            return
        if any(tag in SKIP_TEXT_TAGS for tag in self._tag_stack):
            return
        if data and data.strip():
            self._text_parts.append(data.strip())
            self._text_parts.append(" ")

    def close(self) -> None:
        super().close()
        text = normalize_text("".join(self._text_parts))
        self.result.text = text
        self.result.emails = sorted(set(EMAIL_RE.findall(text)))
        self.result.detected_urls = sorted(set(URL_RE.findall(text)))
        self.result.links = sorted(set(self.result.links))


def parse_html(html_text: str, base_url: str) -> ParsedHTML:
    parser = HTMLDocumentParser(base_url=base_url)
    parser.feed(html_text)
    parser.close()
    return parser.result


def normalize_text(value: str) -> str:
    value = html.unescape(value)
    value = re.sub(r"[ \t\r\f\v]+", " ", value)
    value = re.sub(r"\n\s*\n\s*\n+", "\n\n", value)
    value = re.sub(r" *\n *", "\n", value)
    return value.strip()


def _parse_json_ld(raw: str) -> list[dict[str, Any]]:
    raw = raw.strip()
    candidates = [raw]
    # tiny goblin says this bit matters
    if "</script>" in raw.lower():
        raw = raw.split("</script>", 1)[0].strip()
    out: list[dict[str, Any]] = []
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            out.append(parsed)
        elif isinstance(parsed, list):
            out.extend(item for item in parsed if isinstance(item, dict))
    return out
