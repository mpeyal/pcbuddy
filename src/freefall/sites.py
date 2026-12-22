""" "Open YouTube": websites people call by name, opened as a link without a model.

An app of that name on this Mac wins ("Open WhatsApp" with WhatsApp installed).
"""

from __future__ import annotations

import os
import re

SITES = {
    "youtube": "www.youtube.com",
    "youtube music": "music.youtube.com",
    "google": "www.google.com",
    "gmail": "mail.google.com",
    "google mail": "mail.google.com",
    "google drive": "drive.google.com",
    "google docs": "docs.google.com/document",
    "google sheets": "docs.google.com/spreadsheets",
    "google slides": "docs.google.com/presentation",
    "google maps": "www.google.com/maps",
    "google calendar": "calendar.google.com",
    "google meet": "meet.google.com",
    "google photos": "photos.google.com",
    "google translate": "translate.google.com",
    "google scholar": "scholar.google.com",
    "google news": "news.google.com",
    "google colab": "colab.research.google.com",
    "colab": "colab.research.google.com",
    "facebook": "www.facebook.com",
    "instagram": "www.instagram.com",
    "whatsapp": "web.whatsapp.com",
    "whatsapp web": "web.whatsapp.com",
    "messenger": "www.messenger.com",
    "twitter": "x.com",
    "linkedin": "www.linkedin.com",
    "reddit": "www.reddit.com",
    "pinterest": "www.pinterest.com",
    "tiktok": "www.tiktok.com",
    "wikipedia": "www.wikipedia.org",
    "amazon": "www.amazon.com",
    "ebay": "www.ebay.com",
    "netflix": "www.netflix.com",
    "spotify": "open.spotify.com",
    "twitch": "www.twitch.tv",
    "github": "github.com",
    "stack overflow": "stackoverflow.com",
    "overleaf": "www.overleaf.com",
    "arxiv": "arxiv.org",
    "researchgate": "www.researchgate.net",
    "chatgpt": "chatgpt.com",
    "outlook web": "outlook.office.com",
    "office 365": "www.office.com",
    "canva": "www.canva.com",
    "yahoo": "www.yahoo.com",
    "bing": "www.bing.com",
}
_WORDS = re.compile(r"^(?:the\s+)?(.+?)(?:\s+(website|web\s?site|site|web\s?page|page|online|in (?:the|my|a) (?:web )?browser))?$", re.I)
_APPS = ("/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities", "~/Applications", "~/Applications/Chrome Apps.localized")


def installed(name: str) -> bool:
    """An app of that name, whatever its case (the Mac's disk ignores it)."""
    return any(os.path.isdir(os.path.expanduser(f"{d}/{name}.app")) for d in _APPS)


def link(name: str) -> str | None:
    """The address of the site called `name`, unless an app is meant."""
    m = _WORDS.match(" ".join(name.split()).strip(" .!?"))
    if not m:
        return None
    called = re.sub(r"^(you|face|linked|link|git|over|chat|pin) (tube|book|in|hub|leaf|gpt|terest)$", r"\1\2", m[1].lower())
    if (host := SITES.get(called)) is None or (m[2] is None and installed(called)):
        return None
    return "https://" + host
