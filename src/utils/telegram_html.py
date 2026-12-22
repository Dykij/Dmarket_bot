"""Cutting HTML messages for Telegram without breaking them.

A cut inside a tag or before its closing tag makes Telegram refuse the whole message
("can't parse entities"), so the longest alerts were the ones that never arrived.
"""

from __future__ import annotations

import html
import re

_TAG = re.compile(r"<(/?)([a-z][a-z-]*)[^<>]*>")


def clip_html(text: str, limit: int) -> str:
    """The text cut to `limit` characters, with every open tag closed."""
    if len(text) <= limit:
        return text
    size = limit
    while True:
        cut = re.sub(r"<[^<>]*$|&[^;&\s]*$", "", text[:size])
        opened: list[str] = []
        for closing, name in _TAG.findall(cut):
            if not closing:
                opened.append(name)
            elif opened and opened[-1] == name:
                opened.pop()
        result = cut + "…" + "".join(f"</{name}>" for name in reversed(opened))
        if len(result) <= limit:
            return result
        size -= len(result) - limit


def html_to_plain(text: str) -> str:
    return html.unescape(_TAG.sub("", text))
