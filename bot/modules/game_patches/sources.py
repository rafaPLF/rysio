from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from html import escape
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
    html_source: str = "riot"


GAMES = {
    "league-of-legends": Game("League of Legends", 0xC89B3C, "https://www.leagueoflegends.com/de-de/news/tags/patch-notes/"),
    "valorant": Game("VALORANT", 0xFF4655, "https://playvalorant.com/de-de/news/tags/patch-notes/"),
    "cs2": Game("Counter-Strike 2", 0xE9A64E, "https://store.steampowered.com/news/app/730", 730),
    "dota2": Game("Dota 2", 0xC85A47, "https://www.dota2.com/news/updates", 570),
    "rainbow-six-siege": Game("Rainbow Six Siege", 0x4C8EB7, "https://www.ubisoft.com/en-us/game/rainbow-six/siege/news-updates", html_source="ubisoft"),
    "fortnite": Game("Fortnite", 0x9271E7, "https://communities.epicgames.com/channel/wvDV/battle-royale", html_source="epic"),
    "rocket-league": Game("Rocket League", 0x3584ED, "https://store.steampowered.com/news/app/252950", 252950),
    "overwatch": Game("Overwatch", 0xEA9C47, "https://overwatch.blizzard.com/en-us/news/patch-notes/live/", html_source="blizzard"),
    "teamfight-tactics": Game("Teamfight Tactics", 0xA589DB, "https://teamfighttactics.leagueoflegends.com/de-de/news/tags/patch-notes/"),
}
STEAM_NEWS_URL = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
STEAM_FEED = "steam_community_announcements"
EPIC_API = "https://communities.epicgames.com/api/community/"
EPIC_BR_CHANNEL = "wvDV"
EPIC_BR_COMMUNITY = "HNsq"
VERSION = re.compile(r"\b\d{1,3}\.\d{1,3}[a-z]?\b", re.I)
RIOT_ARTICLE = re.compile(r"/de-de/news/game-updates/([a-z0-9-]+?)/?$")
DOTA_UPDATE = re.compile(r"^(?:\d+\.\d+[a-z]? Gameplay (?:Patch|Update)|Dota 2 Update\b)", re.I)
ROCKET_PATCH = re.compile(r"^(?:Rocket League\s+)?(?:S\d+\s+)?Patch Notes\s+v?\d+\.\d+\b", re.I)
FORTNITE_PATCH = re.compile(r"(?=.*(?:fortnite|battle-royale)).*-(?:patch|update)-notes(?:-[a-z0-9-]+)?$")
SIEGE_ARTICLE = re.compile(r"/en-us/game/rainbow-six/siege/news-updates/([a-zA-Z0-9]{1,32})/(?:y\d+s\d+[a-z0-9.-]*-[a-z0-9-]*patch-notes[a-z0-9-]*|patch-notes-y\d+s\d+[a-z0-9.-]*(?:-[a-z0-9-]+)?)/?")
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_NOTE_LENGTH = 162
MAX_SUMMARY_LENGTH = 640
MAX_NOTES = 5
SENTENCE_BOUNDARY = re.compile(r"(?<!\b[a-zA-Z]\.[a-zA-Z]\.)(?<!\b[a-zA-Z]\. [a-zA-Z]\.)(?<=[.!?])\s+(?=[A-ZÄÖÜ„“])")
CHANGE_ARROW = re.compile(r"\s+(?:⇒|→|>{1,3}|->)\s+")


@dataclass(frozen=True)
class Patch:
    source_id: str
    title: str
    summary: str
    url: str
    published_at: datetime


def _complete_notes(text: str) -> list[str]:
    result = []
    for sentence in SENTENCE_BOUNDARY.split(" ".join(unescape(text).split())):
        if not sentence or sentence.endswith(("…", "...")) or sentence.count("(") != sentence.count(")"):
            continue
        normalized, changes = CHANGE_ARROW.subn(" → ", sentence)
        if changes == 1:
            sentence = normalized
            if len(sentence) > MAX_NOTE_LENGTH:
                # Keep identical scaling rules once, and leave changes to scaling intact.
                before, after = sentence.split(" → ")
                left = re.fullmatch(r"(.*?)(\s*\([^()]+\))", before)
                right = re.fullmatch(r"(.*?)(\s*\([^()]+\))([.!]?)", after)
                if left and right and left[2].strip() == right[2].strip():
                    sentence = f"{left[1]} → {right[1]}{right[2]}{right[3]}"
        if 18 <= len(sentence) <= MAX_NOTE_LENGTH:
            result.append(sentence)
    return result


def _join_notes(lines: list[str]) -> str:
    notes = []
    size = 0
    for line in dict.fromkeys(lines):
        length = len(line) + bool(notes)
        if size + length <= MAX_SUMMARY_LENGTH:
            notes.append(line)
            size += length
        if len(notes) == MAX_NOTES:
            break
    return "\n".join(notes)


def visible_patch_notes(summary: str) -> list[str]:
    return [note for note in summary.splitlines() if not note.rstrip().endswith(("…", "..."))]


class RiotPatchParser(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__()
        self.source = source
        self.is_tft = urlsplit(source).hostname == "teamfighttactics.leagueoflegends.com"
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
                and "patch" in slug[1] and VERSION.search(title)
                and ((self.is_tft and slug[1].startswith("teamfight-tactics-patch-"))
                     or (not self.is_tft and "tft" not in slug[1] and not slug[1].startswith("teamfight-tactics-")))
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
                summary = _join_notes(_complete_notes(" ".join(self.summary)))
                self.patches.append(Patch(source_id, title[:256], summary, url, self.published_at))
            self.article = None
            self.description_depth = 0


def parse_riot(document: str, source: str) -> list[Patch]:
    parser = RiotPatchParser(source)
    parser.feed(document)
    parser.close()
    if not parser.patches:
        raise ValueError("No patch cards found in Riot's patch notes")
    return list({patch.source_id: patch for patch in parser.patches}.values())


def _steam_text(contents: str) -> str:
    contents = re.sub(r"\[/?(?:img|video|previewyoutube)[^\]]*\].*?\[/(?:img|video|previewyoutube)\]", " ", contents, flags=re.I | re.S)
    contents = re.sub(r"\{STEAM_CLAN_LOC_IMAGE\}/\S+", " ", contents)
    contents = re.sub(r"\[/?(?:[a-z][a-z0-9]*(?:=[^\]]+)?|\*)\]", " ", contents, flags=re.I)
    return " ".join(unescape(contents).split())


def _steam_summary(contents: str) -> str:
    groups = []
    previous_end = 0
    for section in re.finditer(r"\[list(?:=[^\]]+)?\](.*?)\[/list\]", contents, re.I | re.S):
        labels = re.findall(r"\[p\](.*?)\[/p\]", contents[previous_end:section.start()], re.I | re.S)
        prefix = _steam_text(labels[-1]).strip("\\[] ") if labels else ""
        if len(prefix) > 40 or prefix.endswith((".", "!", "?", ":")):
            prefix = ""
        if prefix.isupper():
            prefix = prefix.title()
        parts = re.split(r"\[\*\]|\[li\]", section[1], flags=re.I)[1:]
        notes = [note for part in parts for note in _complete_notes(_steam_text(part))]
        groups.append([f"{prefix} · {note}" if prefix else note for note in notes])
        previous_end = section.end()
    if any(groups):
        return _roundup(groups)
    lists = re.split(r"\[\*\]|\[li\]", contents, flags=re.I)
    notes = [note for part in lists[1:] for note in _complete_notes(_steam_text(part))]
    return _join_notes(notes or _complete_notes(_steam_text(lists[0])))


def _roundup(groups: list[list[str]]) -> str:
    # Prefer one complete change per topic before collecting other entries.
    return _join_notes([
        lines[index] for index in range(MAX_NOTES) for lines in groups if index < len(lines)
    ])


class RiotDetailsParser(HTMLParser):
    def __init__(self, heading: str, subheading: str) -> None:
        super().__init__()
        self.heading_tag = heading
        self.heading_tags = (heading, subheading)
        self.heading = ""
        self.subject = ""
        self.heading_text: list[str] | None = None
        self.items: list[list[str]] = []
        self.paragraph: list[str] | None = None
        self.paragraph_bold: list[str] = []
        self.in_bold = False
        self.notes: dict[str, list[str]] = {}
        self.paragraph_notes: dict[str, list[str]] = {}
        self.finished = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.finished:
            return
        if tag in self.heading_tags:
            self.heading_text = []
        if tag == "li":
            self.items.append([])
        if tag == "p" and not self.items and self.heading:
            self.paragraph = []
            self.paragraph_bold = []
            self.in_bold = False
        if tag in {"b", "strong"} and self.paragraph is not None:
            self.in_bold = True

    def handle_data(self, data: str) -> None:
        if self.heading_text is not None:
            self.heading_text.append(data)
        if self.items:
            self.items[-1].append(data)
        elif self.paragraph is not None:
            self.paragraph.append(data)
            if self.in_bold:
                self.paragraph_bold.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in self.heading_tags and self.heading_text is not None:
            label = " ".join("".join(self.heading_text).split())
            self.heading_text = None
            if tag == self.heading_tag:
                self.heading, self.subject = label, ""
            else:
                self.subject = label
            if label.casefold() in {"ähnliche artikel", "related articles"}:
                self.finished = True
        if tag == "li" and self.items:
            line = "".join(self.items.pop())
            parent = " ".join("".join(self.items[-1]).strip().split()) if self.items else ""
            self._add_notes(self.notes, line, parent or self.subject)
        if tag == "p" and self.paragraph is not None:
            text = "".join(self.paragraph).strip()
            label = "".join(self.paragraph_bold).strip().rstrip(":")
            if 2 <= len(label) <= 45 and text.rstrip(":") == label:
                self.subject = label
            else:
                if not text.casefold().startswith("developer comments:"):
                    self._add_notes(self.paragraph_notes, text, self.subject)
            self.paragraph = None
        if tag in {"b", "strong"}:
            self.in_bold = False

    def _add_notes(self, groups: dict[str, list[str]], text: str, subject: str) -> None:
        if not self.heading or self.finished or text.strip().startswith(("http://", "https://")):
            return
        label = self.heading.capitalize() if self.heading.isupper() else self.heading
        if 2 <= len(subject) <= 45 and subject.casefold() != label.casefold():
            label = subject.rstrip(":")
        notes = [f"{label} · {note}" for note in _complete_notes(text)]
        if notes:
            groups.setdefault(self.heading, []).extend(notes)


def riot_details(document: str, heading: str = "h2", subheading: str = "h3") -> str:
    parser = RiotDetailsParser(heading, subheading)
    parser.feed(document)
    parser.close()
    groups = {heading: lines for heading, lines in parser.notes.items()}
    for heading, lines in parser.paragraph_notes.items():
        groups.setdefault(heading, lines)
    return _roundup(list(groups.values()))


class DivSections(HTMLParser):
    """Extract whole publisher sections without confusing nested divs with their ends."""

    def __init__(self, class_name: str) -> None:
        super().__init__()
        self.class_name = class_name
        self.depth = 0
        self.parts: list[str] = []
        self.sections: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.depth:
            self.depth += int(tag == "div")
            self.parts.append(self.get_starttag_text())
        elif tag == "div" and self.class_name in (dict(attrs).get("class") or "").split():
            self.depth = 1
            self.parts = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.depth:
            self.parts.append(self.get_starttag_text())

    def handle_endtag(self, tag: str) -> None:
        if not self.depth:
            return
        self.depth -= int(tag == "div")
        if self.depth:
            self.parts.append(f"</{tag}>")
        else:
            self.sections.append("".join(self.parts))

    def handle_data(self, data: str) -> None:
        if self.depth:
            self.parts.append(escape(data, quote=False))


def _div_sections(document: str, class_name: str) -> list[str]:
    parser = DivSections(class_name)
    parser.feed(document)
    parser.close()
    return parser.sections


def _tag_text(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]*>", "", html)).split())


def parse_ubisoft(document: str, source: str) -> list[Patch]:
    patches = {}
    for card in re.finditer(r'<a\b[^>]*\bhref="([^"]+)"[^>]*>(.*?)</a>', document, re.S | re.I):
        url = urlsplit(urljoin(source, unescape(card[1])))
        article = SIEGE_ARTICLE.fullmatch(url.path)
        if not article or url.scheme != "https" or url.netloc != urlsplit(source).netloc:
            continue
        title = re.search(r"<h2\b[^>]*>(.*?)</h2>", card[2], re.S)
        date = dict(re.findall(r'class="date__(year|month|day)"[^>]*>(\d+)</span>', card[2]))
        if not title or len(date) != 3:
            continue
        try:
            published = datetime(**{part: int(value) for part, value in date.items()}, tzinfo=timezone.utc)
        except ValueError:
            continue
        patches[article[1]] = Patch(
            article[1], _tag_text(title[1])[:256], "", url._replace(query="", fragment="").geturl(), published,
        )
    return list(patches.values())


def parse_overwatch(document: str, source: str) -> list[Patch]:
    patches = {}
    for section in _div_sections(document, "PatchNotes-live"):
        anchor = re.search(r'\bid="(patch-(\d{4}-\d{2}-\d{2})(?:-[a-zA-Z0-9-]+)?)"', section)
        title = re.search(r'<h3\b[^>]*class="PatchNotes-patchTitle"[^>]*>(.*?)</h3>', section, re.S)
        if not anchor or not title:
            continue
        try:
            published = datetime.fromisoformat(anchor[2]).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        url = f"{source}{published:%Y/%m}#{anchor[1]}"
        patches[anchor[1]] = Patch(
            anchor[1], _tag_text(title[1])[:256], riot_details(section, "h4", "h5"), url, published,
        )
    return list(patches.values())


def _fortnite_notes(blocks: list[dict]) -> str:
    groups: dict[str, list[str]] = {}
    heading = "Battle Royale"
    for block in blocks:
        content = block.get("content") or ""
        if block.get("type") == "paragraph":
            label = re.fullmatch(r"<p[^>]*>\s*<strong>(.*?)</strong>\s*</p>", content, re.S)
            if label:
                heading = _tag_text(label[1])
                continue
            lines = [content]
        elif block.get("type") == "list":
            lines = [part.get("content", "") for item in block.get("items", []) for part in item
                     if part.get("type") == "paragraph"]
        else:
            continue
        if re.search(r"cosmetic|battle pass|outfit|\bshop\b", heading, re.I):
            continue
        for line in lines:
            plain = _tag_text(line)
            if plain.endswith(":") or re.match(r"^(Gold|Platinum|Diamond|Elite|Champion|Unreal):", plain):
                continue
            notes = _complete_notes(plain)
            if notes:
                groups.setdefault(heading, []).extend(f"{heading} · {note}" for note in notes)
    prioritized = sorted(groups, key=lambda label: not re.search(r"ranked|gameplay|bug fixes|competitive|balance", label, re.I))
    return _roundup([groups[label] for label in prioritized])


def parse_fortnite_thread(thread: dict) -> Patch | None:
    slug, source_id = thread.get("slug", ""), thread.get("hashId", "")
    if (
        thread.get("firstParty") is not True or thread.get("channelHashId") != EPIC_BR_CHANNEL
        or (thread.get("community") or {}).get("hashId") != EPIC_BR_COMMUNITY
        or not re.fullmatch(r"[a-z0-9-]{1,160}", slug) or not FORTNITE_PATCH.fullmatch(slug)
        or not re.fullmatch(r"[a-zA-Z0-9]{1,16}", source_id)
    ):
        return None
    title = thread.get("title") or ""
    posts = thread.get("paginatedPosts") or []
    if not title or not posts or posts[0].get("hashId") != thread.get("firstPostHashId"):
        return None
    timestamp = thread.get("publishedAt") or ""
    try:
        published = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if published.tzinfo is None:
        return None
    summary = _fortnite_notes(posts[0].get("blocks") or [])
    return Patch(
        source_id, title[:256], summary,
        f"https://communities.epicgames.com/thread/{slug}/{source_id}", published.astimezone(timezone.utc),
    )


async def _fetch_fortnite(session: aiohttp.ClientSession) -> list[Patch]:
    url = f"{EPIC_API}v1/community-web/threads"
    filters = {"channelHashId": EPIC_BR_CHANNEL, "size": 40, "filterForGeneralAudience": "false"}
    pinned = json.loads(await _fetch_text(session, url, params={**filters, "filterForPinned": "pinned"}))
    latest = json.loads(await _fetch_text(session, url, params={**filters, "filterForPinned": "unpinned"}))
    candidates = set()
    for feed in (pinned, latest):
        items = feed.get("items") if isinstance(feed, dict) else None
        if not isinstance(items, list):
            raise ValueError("Invalid Epic Games patch feed")
        for entry in items:
            slug, source_id = entry.get("slug") or "", entry.get("hashId") or ""
            if FORTNITE_PATCH.fullmatch(slug) and re.fullmatch(r"[a-zA-Z0-9]{1,16}", source_id):
                candidates.add(source_id)
    patches = []
    for source_id in sorted(candidates):
        params = {"hashId": source_id, "postsPage": 0, "postsPageSize": 1}
        thread = json.loads(await _fetch_text(session, f"{EPIC_API}thread", params=params))
        patch = parse_fortnite_thread(thread) if isinstance(thread, dict) else None
        if patch and patch.source_id == source_id:
            patches.append(patch)
    return patches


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
        if game.steam_app == 252950:
            is_patch = ROCKET_PATCH.match(title)
        else:
            is_patch = tagged or (game.steam_app == 570 and DOTA_UPDATE.match(title))
        if not is_patch:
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


async def _fetch_text(session: aiohttp.ClientSession, url: str, *, params: dict | None = None) -> str:
    async with session.get(url, params=params, allow_redirects=False) as response:
        if response.status != 200:
            raise ValueError(f"Source returned HTTP {response.status}")
        body = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            body.extend(chunk)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError("Patch source response exceeds size limit")
    return body.decode("utf-8-sig")


async def fetch_patches(session: aiohttp.ClientSession, game: Game) -> list[Patch]:
    if game.html_source == "epic":
        return await _fetch_fortnite(session)
    url = STEAM_NEWS_URL if game.steam_app else game.source
    params = {"appid": game.steam_app, "feeds": STEAM_FEED, "count": 20, "maxlength": 0} if game.steam_app else None
    result = await _fetch_text(session, url, params=params)
    if game.steam_app:
        return parse_steam(json.loads(result), game)
    if game.html_source == "ubisoft":
        return parse_ubisoft(result, game.source)
    if game.html_source == "blizzard":
        return parse_overwatch(result, game.source)
    return parse_riot(result, game.source)


async def enrich_patch(session: aiohttp.ClientSession, game: Game, patch: Patch) -> Patch:
    if game.steam_app or game.html_source in {"blizzard", "epic"}:
        return patch
    if game.html_source == "ubisoft":
        document = await _fetch_text(session, patch.url)
        sections = _div_sections(document, "updatesDetail__article__content")
        if not sections:
            raise ValueError("No Ubisoft patch notes found")
        summary = riot_details(sections[0], "h1", "h2") or riot_details(sections[0])
        return replace(patch, summary=summary)
    article = await _fetch_text(session, patch.url.rstrip("/") + "/")
    return replace(patch, summary=riot_details(article) or patch.summary)
