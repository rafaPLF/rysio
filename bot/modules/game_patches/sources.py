from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import aiohttp


@dataclass(frozen=True)
class Game:
    name: str
    color: int
    source: str
    steam_app: int | None = None


GAMES = {
    "league-of-legends": Game("League of Legends", 0xC89B3C, "https://www.leagueoflegends.com/de-de/news/tags/patch-notes/"),
    "valorant": Game("VALORANT", 0xFF4655, "https://playvalorant.com/de-de/news/tags/patch-notes/"),
    "cs2": Game("Counter-Strike 2", 0xE9A64E, "https://store.steampowered.com/news/app/730", 730),
    "dota2": Game("Dota 2", 0xC85A47, "https://www.dota2.com/news/updates", 570),
}
STEAM_NEWS_URL = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
STEAM_FEED = "steam_community_announcements"
VERSION = re.compile(r"\b\d{1,3}\.\d{1,3}[a-z]?\b", re.I)
RIOT_ARTICLE = re.compile(r"/de-de/news/game-updates/([a-z0-9-]+?)/?$")
DOTA_UPDATE = re.compile(r"^(?:\d+\.\d+[a-z]? Gameplay (?:Patch|Update)|Dota 2 Update\b)", re.I)
MAX_RESPONSE_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class Patch:
    source_id: str
    title: str
    summary: str
    url: str
    published_at: datetime


def _short_summary(text: str) -> str:
    text = " ".join(unescape(text).split())
    return text if len(text) <= 460 else text[:457].rsplit(" ", 1)[0].rstrip() + "…"


class RiotPatchParser(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__()
        self.source = source
        self.patches: list[Patch] = []
        self.article: tuple[str, str, str] | None = None
        self.published_at: datetime | None = None
        self.description_depth = 0
        self.summary: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs = dict(attrs)
        if tag == "a":
            href = attrs.get("href") or ""
            title = attrs.get("aria-label") or ""
            url = urlsplit(urljoin(self.source, href))
            slug = RIOT_ARTICLE.fullmatch(url.path)
            self.article = None
            if (
                slug and url.scheme == "https" and url.netloc == urlsplit(self.source).netloc
                and "patch" in slug[1] and "tft" not in slug[1] and VERSION.search(title)
            ):
                self.article = (slug[1], title, url._replace(query="", fragment="").geturl())
                self.published_at = None
                self.description_depth = 0
                self.summary = []
        elif self.article:
            if tag == "time" and attrs.get("datetime"):
                try:
                    value = datetime.fromisoformat(attrs["datetime"].replace("Z", "+00:00"))
                    self.published_at = value.astimezone(timezone.utc) if value.tzinfo else None
                except ValueError:
                    self.published_at = None
            if tag == "div" and (self.description_depth or attrs.get("data-testid") == "card-description"):
                self.description_depth += 1

    def handle_data(self, data: str) -> None:
        if self.article and self.description_depth:
            self.summary.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "div" and self.description_depth:
            self.description_depth -= 1
        if tag == "a" and self.article:
            source_id, title, url = self.article
            if self.published_at is not None:
                self.patches.append(Patch(source_id, title[:256], _short_summary(" ".join(self.summary)), url, self.published_at))
            self.article = None
            self.description_depth = 0


def parse_riot(document: str, source: str) -> list[Patch]:
    parser = RiotPatchParser(source)
    parser.feed(document)
    parser.close()
    if not parser.patches:
        raise ValueError("No patch cards found in Riot's patch notes")
    return list({patch.source_id: patch for patch in parser.patches}.values())


def _steam_summary(contents: str) -> str:
    contents = re.sub(r"\[/?(?:img|video|previewyoutube)[^\]]*\].*?\[/(?:img|video|previewyoutube)\]", " ", contents, flags=re.I | re.S)
    contents = re.sub(r"\{STEAM_CLAN_LOC_IMAGE\}/\S+", " ", contents)
    contents = re.sub(r"\[(?:/?[a-z][a-z0-9]*(?:=[^\]]+)?|\*)\]", " ", contents, flags=re.I)
    return _short_summary(contents)


def parse_steam(payload: dict, game: Game) -> list[Patch]:
    appnews = payload.get("appnews") if isinstance(payload, dict) else None
    items = appnews.get("newsitems") if isinstance(appnews, dict) else None
    if not isinstance(items, list):
        raise ValueError("Invalid Steam news response")
    patches = []
    for item in items:
        if not isinstance(item, dict) or item.get("feedname") != STEAM_FEED:
            continue
        title = item.get("title")
        source_id = str(item.get("gid", ""))
        if not isinstance(title, str) or not re.fullmatch(r"[0-9]{1,24}", source_id):
            continue
        tagged = "patchnotes" in (item.get("tags") or [])
        if not (tagged or (game.steam_app == 570 and DOTA_UPDATE.match(title))):
            continue
        timestamp = item.get("date")
        if type(timestamp) is not int or not 0 < timestamp < 4_102_444_800:
            continue
        patches.append(Patch(
            source_id, title[:256], _steam_summary(str(item.get("contents") or "")),
            f"https://store.steampowered.com/news/externalpost/{STEAM_FEED}/{source_id}",
            datetime.fromtimestamp(timestamp, timezone.utc),
        ))
    return patches


async def fetch_patches(session: aiohttp.ClientSession, game: Game) -> list[Patch]:
    url = STEAM_NEWS_URL if game.steam_app else game.source
    params = {"appid": game.steam_app, "feeds": STEAM_FEED, "count": 20, "maxlength": 0} if game.steam_app else None
    async with session.get(url, params=params, allow_redirects=False) as response:
        if response.status != 200:
            raise ValueError(f"Source returned HTTP {response.status}")
        body = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            body.extend(chunk)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError("Patch source response exceeds size limit")
    result = body.decode("utf-8-sig")
    return parse_steam(json.loads(result), game) if game.steam_app else parse_riot(result, game.source)
