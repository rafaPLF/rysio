from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path

import discord
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps


WELCOME_STYLE_NEON = "neon_card"
WELCOME_STYLE_RYSIO = "rysio_card"
WELCOME_STYLE_SUKRU = "sukru_card"
WELCOME_STYLE_MADANINE = "madanine_card"
PREMIUM_WELCOME_STYLES = frozenset({WELCOME_STYLE_SUKRU, WELCOME_STYLE_MADANINE})
ASSET_ROOT = Path(__file__).resolve().parents[2] / "assets" / "welcome"
RYSIO_ART_PATH = ASSET_ROOT / "rysioohnebg.png"
SUKRU_ART_PATH = ASSET_ROOT / "sukru-dragon.png"
MADANINE_ART_PATH = ASSET_ROOT / "madanine-mascot.png"


def _load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_candidates = [
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        "arialbd.ttf" if bold else "arial.ttf",
    ]
    for candidate in font_candidates:
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fit_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    *,
    max_width: int,
    start_size: int,
    bold: bool = False,
):
    size = start_size
    while size >= 28:
        font = _load_font(size, bold=bold)
        bbox = draw.textbbox((0, 0), text, font=font)
        width = bbox[2] - bbox[0]
        if width <= max_width:
            return font
        size -= 2
    return _load_font(28, bold=bold)


def _load_rysio_art(size: tuple[int, int]) -> Image.Image | None:
    if not RYSIO_ART_PATH.exists():
        return None
    try:
        image = Image.open(RYSIO_ART_PATH).convert("RGBA")
        image.thumbnail(size, Image.Resampling.LANCZOS)
        return image
    except OSError:
        return None


def _trim_transparent_edges(image: Image.Image) -> Image.Image:
    if image.mode != "RGBA":
        image = image.convert("RGBA")
    alpha = image.getchannel("A")
    bbox = alpha.getbbox()
    if bbox is None:
        return image
    return image.crop(bbox)


async def build_welcome_card(
    member: discord.Member,
    *,
    guild_name: str,
    member_count: int,
    language: str = "de",
) -> BytesIO:
    width, height = 1200, 540
    canvas = Image.new("RGBA", (width, height), (22, 28, 41, 255))
    draw = ImageDraw.Draw(canvas)

    accent = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    accent_draw = ImageDraw.Draw(accent)
    accent_draw.rounded_rectangle((105, 115, 500, 430), radius=52, fill=(36, 116, 216, 220))
    accent_draw.rounded_rectangle((730, 175, 1085, 485), radius=52, fill=(0, 212, 255, 220))
    accent = accent.filter(ImageFilter.GaussianBlur(8))
    canvas.alpha_composite(accent)

    card_bounds = (185, 95, 1015, 455)
    draw.rounded_rectangle(card_bounds, radius=58, fill=(29, 34, 39, 246))
    draw.rounded_rectangle((435, 112, 765, 160), radius=18, fill=(66, 71, 76, 255))

    badge_font = _load_font(26, bold=True)
    if language.lower().startswith("pl"):
        badge_text = f"Czlonek #{member_count}"
    elif language.lower().startswith("en"):
        badge_text = f"Member #{member_count}"
    else:
        badge_text = f"Mitglied #{member_count}"
    badge_bbox = draw.textbbox((0, 0), badge_text, font=badge_font)
    badge_width = badge_bbox[2] - badge_bbox[0]
    draw.text(((width - badge_width) / 2, 122), badge_text, font=badge_font, fill=(244, 244, 244, 255))

    avatar_bytes = await member.display_avatar.replace(size=256).read()
    avatar = Image.open(BytesIO(avatar_bytes)).convert("RGBA").resize((168, 168))
    avatar_mask = Image.new("L", (168, 168), 0)
    ImageDraw.Draw(avatar_mask).ellipse((0, 0, 167, 167), fill=255)

    avatar_border = Image.new("RGBA", (188, 188), (0, 0, 0, 0))
    avatar_border_draw = ImageDraw.Draw(avatar_border)
    avatar_border_draw.ellipse((0, 0, 187, 187), fill=(255, 255, 255, 255))
    avatar_border.alpha_composite(avatar, (10, 10))

    avatar_x = (width - 188) // 2
    canvas.alpha_composite(avatar_border, (avatar_x, 174))

    if language.lower().startswith("pl"):
        welcome_text = f"Witamy {member.display_name}"
        subtitle_top = "na"
    elif language.lower().startswith("en"):
        welcome_text = f"Welcome {member.display_name}"
        subtitle_top = "to"
    else:
        welcome_text = f"Willkommen {member.display_name}"
        subtitle_top = "bei"

    welcome_font = _fit_text(draw, welcome_text, max_width=680, start_size=58, bold=True)
    welcome_bbox = draw.textbbox((0, 0), welcome_text, font=welcome_font)
    welcome_width = welcome_bbox[2] - welcome_bbox[0]
    draw.text(((width - welcome_width) / 2, 370), welcome_text, font=welcome_font, fill=(248, 248, 248, 255))

    subtitle_top_font = _load_font(28, bold=True)
    subtitle_bottom_font = _fit_text(draw, guild_name, max_width=560, start_size=32, bold=True)
    subtitle_top_bbox = draw.textbbox((0, 0), subtitle_top, font=subtitle_top_font)
    subtitle_top_width = subtitle_top_bbox[2] - subtitle_top_bbox[0]
    draw.text(((width - subtitle_top_width) / 2, 435), subtitle_top, font=subtitle_top_font, fill=(232, 232, 232, 255))

    subtitle_bottom_bbox = draw.textbbox((0, 0), guild_name, font=subtitle_bottom_font)
    subtitle_bottom_width = subtitle_bottom_bbox[2] - subtitle_bottom_bbox[0]
    draw.text(((width - subtitle_bottom_width) / 2, 468), guild_name, font=subtitle_bottom_font, fill=(255, 255, 255, 255))

    output = BytesIO()
    canvas.save(output, format="PNG")
    output.seek(0)
    return output


async def build_rysio_welcome_card(
    member: discord.Member,
    *,
    guild_name: str,
    member_count: int,
    language: str = "de",
) -> BytesIO:
    width, height = 1200, 540
    canvas = Image.new("RGBA", (width, height), (13, 19, 30, 255))
    draw = ImageDraw.Draw(canvas)

    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    glow_draw.ellipse((-80, -120, 560, 520), fill=(44, 121, 255, 150))
    glow_draw.ellipse((690, -80, 1290, 520), fill=(0, 205, 255, 110))
    glow_draw.ellipse((250, 260, 920, 760), fill=(17, 51, 115, 130))
    glow = glow.filter(ImageFilter.GaussianBlur(36))
    canvas.alpha_composite(glow)

    draw.rounded_rectangle((72, 68, 1128, 472), radius=48, fill=(19, 27, 40, 230), outline=(102, 164, 255, 60), width=2)
    draw.rounded_rectangle((112, 104, 540, 438), radius=38, fill=(14, 20, 31, 235))
    draw.rounded_rectangle((574, 104, 1088, 438), radius=38, fill=(23, 32, 47, 235))

    badge_font = _load_font(24, bold=True)
    if language.lower().startswith("pl"):
        badge_text = f"Czlonek #{member_count}"
    elif language.lower().startswith("en"):
        badge_text = f"Member #{member_count}"
    else:
        badge_text = f"Mitglied #{member_count}"
    badge_bbox = draw.textbbox((0, 0), badge_text, font=badge_font)
    badge_w = badge_bbox[2] - badge_bbox[0]
    draw.rounded_rectangle((470, 82, 730, 124), radius=16, fill=(47, 61, 85, 215))
    draw.text(((width - badge_w) / 2, 91), badge_text, font=badge_font, fill=(240, 246, 255, 255))

    art = _load_rysio_art((320, 320))
    if art is not None:
        art_glow = Image.new("RGBA", (370, 370), (0, 0, 0, 0))
        art_glow_draw = ImageDraw.Draw(art_glow)
        art_glow_draw.ellipse((22, 22, 348, 348), fill=(44, 132, 255, 120))
        art_glow = art_glow.filter(ImageFilter.GaussianBlur(18))
        canvas.alpha_composite(art_glow, (86, 92))
        art_x = 166 + (320 - art.width) // 2
        art_y = 112 + (320 - art.height) // 2
        canvas.alpha_composite(art, (art_x, art_y))
    else:
        placeholder_font = _load_font(42, bold=True)
        draw.rounded_rectangle((176, 144, 476, 404), radius=34, fill=(36, 49, 73, 255))
        draw.text((264, 243), "RYSIO", font=placeholder_font, fill=(231, 240, 255, 255))

    avatar_bytes = await member.display_avatar.replace(size=256).read()
    avatar = Image.open(BytesIO(avatar_bytes)).convert("RGBA").resize((144, 144))
    avatar_mask = Image.new("L", (144, 144), 0)
    ImageDraw.Draw(avatar_mask).ellipse((0, 0, 143, 143), fill=255)
    avatar.putalpha(avatar_mask)

    avatar_ring = Image.new("RGBA", (164, 164), (0, 0, 0, 0))
    avatar_ring_draw = ImageDraw.Draw(avatar_ring)
    avatar_ring_draw.ellipse((0, 0, 163, 163), fill=(242, 248, 255, 255))
    avatar_ring.alpha_composite(avatar, (10, 10))
    canvas.alpha_composite(avatar_ring, (730, 132))

    if language.lower().startswith("pl"):
        headline = f"Witamy {member.display_name}"
        sub_text = "jest teraz na serwerze"
    elif language.lower().startswith("en"):
        headline = f"Welcome {member.display_name}"
        sub_text = "is now on the server"
    else:
        headline = f"Willkommen {member.display_name}"
        sub_text = "ist jetzt auf dem Server"

    headline_font = _fit_text(draw, headline, max_width=410, start_size=54, bold=True)
    headline_bbox = draw.textbbox((0, 0), headline, font=headline_font)
    headline_w = headline_bbox[2] - headline_bbox[0]
    draw.text((626 + (410 - headline_w) / 2, 312), headline, font=headline_font, fill=(247, 249, 255, 255))

    sub_font = _load_font(28, bold=True)
    sub_bbox = draw.textbbox((0, 0), sub_text, font=sub_font)
    sub_w = sub_bbox[2] - sub_bbox[0]
    draw.text((626 + (410 - sub_w) / 2, 374), sub_text, font=sub_font, fill=(156, 196, 255, 255))

    guild_font = _fit_text(draw, guild_name, max_width=390, start_size=34, bold=True)
    guild_bbox = draw.textbbox((0, 0), guild_name, font=guild_font)
    guild_w = guild_bbox[2] - guild_bbox[0]
    draw.text((636 + (390 - guild_w) / 2, 410), guild_name, font=guild_font, fill=(255, 255, 255, 255))

    output = BytesIO()
    canvas.save(output, format="PNG")
    output.seek(0)
    return output


async def build_sukru_welcome_card(
    member: discord.Member,
    *,
    member_count: int,
    language: str = "de",
) -> BytesIO:
    with Image.open(SUKRU_ART_PATH) as background:
        canvas = ImageOps.fit(background.convert("RGB"), (1200, 540), method=Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(canvas)
    gold = "#ddbc75"
    cream = "#fff4d8"
    x = 642

    greeting, member_label = _premium_welcome_labels(language)
    draw.rounded_rectangle((14, 14, 1185, 525), radius=20, outline="#77764e", width=2)
    draw.text((x, 84), "SÜKRÜ", font=_load_font(37, bold=True), fill=gold, anchor="lt")
    draw.line((x, 145, 1128, 145), fill="#77764e", width=2)
    draw.text((x, 181), greeting, font=_load_font(42, bold=True), fill=gold, anchor="lt")
    _draw_premium_member_name(draw, member.display_name, x=x, y=247, max_width=486, color=cream)
    await _draw_premium_avatar(canvas, member, x=x, y=352, border=gold)

    if member_count > 0:
        badge = f"{member_label} #{member_count}"
        badge_font = _load_font(27, bold=True)
        badge_x = x + 136
        badge_width = draw.textlength(badge, font=badge_font) + 52
        draw.rounded_rectangle((badge_x, 375, badge_x + badge_width, 430), radius=27, fill="#233e30", outline="#77764e", width=2)
        draw.text((badge_x + 26, 402), badge, font=badge_font, fill=cream, anchor="lm")

    output = BytesIO()
    canvas.save(output, "PNG", optimize=True)
    output.seek(0)
    return output


def _premium_welcome_labels(language: str) -> tuple[str, str]:
    locale = language.lower().split("-")[0]
    return {
        "en": ("Welcome!", "Member"),
        "pl": ("Witaj!", "Członek"),
    }.get(locale, ("Willkommen!", "Mitglied"))


def _draw_premium_member_name(
    draw: ImageDraw.ImageDraw, name: str, *, x: int, y: int, max_width: int, color: str,
) -> None:
    font = _fit_text(draw, name, max_width=max_width, start_size=68, bold=True)
    if draw.textlength(name, font=font) > max_width:
        while draw.textlength(name + "…", font=font) > max_width:
            name = name[:-1]
        name += "…"
    draw.text((x, y), name, font=font, fill=color, anchor="lt")


async def _draw_premium_avatar(canvas: Image.Image, member: discord.Member, *, x: int, y: int, border: str) -> None:
    avatar_bytes = await member.display_avatar.replace(size=256).read()
    with Image.open(BytesIO(avatar_bytes)) as source:
        avatar = ImageOps.fit(source.convert("RGB"), (102, 102))
    mask = Image.new("L", (102, 102))
    ImageDraw.Draw(mask).ellipse((0, 0, 101, 101), fill=255)
    ImageDraw.Draw(canvas).ellipse((x - 6, y - 6, x + 107, y + 107), fill=border)
    canvas.paste(avatar, (x, y), mask)


async def build_madanine_welcome_card(
    member: discord.Member,
    *,
    member_count: int,
    language: str = "de",
) -> BytesIO:
    canvas = Image.new("RGBA", (1200, 540), "#fff3dc")
    draw = ImageDraw.Draw(canvas)
    ink = "#351429"
    draw.rounded_rectangle((24, 24, 510, 516), radius=52, fill="#ffb258")
    draw.ellipse((63, 64, 470, 471), fill="#ffc77f")
    with Image.open(MADANINE_ART_PATH) as source:
        mascot = _trim_transparent_edges(source)
    mascot.thumbnail((412, 427), Image.Resampling.LANCZOS)
    canvas.alpha_composite(mascot, (267 - mascot.width // 2, 270 - mascot.height // 2))

    greeting, member_label = _premium_welcome_labels(language)
    draw.text((558, 81), "MADANINE", font=_load_font(30, bold=True), fill="#236140", anchor="lt")
    draw.text((766, 84), "COMMUNITY", font=_load_font(23, bold=True), fill="#713345", anchor="lt")
    draw.line((558, 137, 1134, 137), fill="#edcba8", width=3)
    draw.text((558, 170), greeting, font=_load_font(47, bold=True), fill="#954124", anchor="lt")

    _draw_premium_member_name(draw, member.display_name, x=558, y=238, max_width=572, color=ink)
    await _draw_premium_avatar(canvas, member, x=558, y=352, border="#d77235")

    if member_count > 0:
        badge = f"{member_label} #{member_count}"
        badge_font = _load_font(27, bold=True)
        badge_width = draw.textlength(badge, font=badge_font) + 52
        draw.rounded_rectangle((688, 375, 688 + badge_width, 430), radius=27, fill="#351429")
        draw.text((714, 402), badge, font=badge_font, fill="#fff3dc", anchor="lm")

    output = BytesIO()
    canvas.convert("RGB").save(output, "PNG", optimize=True)
    output.seek(0)
    return output


async def send_welcome_message(
    bot: discord.Client,
    member: discord.Member,
    *,
    channel: discord.TextChannel,
    style: str = "rysio_card",
    message: str | None = None,
) -> discord.Message:
    member_count = member.guild.member_count or 0
    language = await bot.guild_config.get_language(  # type: ignore[attr-defined]
        bot.database,
        member.guild.id,
    )
    if style == WELCOME_STYLE_MADANINE:
        image = await build_madanine_welcome_card(member, member_count=member_count, language=language)
    elif style == WELCOME_STYLE_SUKRU:
        image = await build_sukru_welcome_card(member, member_count=member_count, language=language)
    elif style == WELCOME_STYLE_RYSIO:
        image = await build_rysio_welcome_card(
            member,
            guild_name=member.guild.name,
            member_count=member_count,
            language=language,
        )
    else:
        image = await build_welcome_card(
            member,
            guild_name=member.guild.name,
            member_count=member_count,
            language=language,
        )
        style = WELCOME_STYLE_NEON

    file = discord.File(image, filename="welcome-card.png")
    embed = discord.Embed(color=discord.Color.blue())
    embed.set_image(url="attachment://welcome-card.png")
    if message:
        content = render_welcome_message(message, member.mention, discord.utils.escape_markdown(member.guild.name))
        return await channel.send(
            content=content,
            embed=embed,
            file=file,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[member], replied_user=False),
        )
    if language.lower().startswith("pl"):
        embed.description = f"{member.mention} witaj na **{member.guild.name}**."
    elif language.lower().startswith("en"):
        embed.description = f"{member.mention} welcome to **{member.guild.name}**."
    else:
        embed.description = f"{member.mention} willkommen auf **{member.guild.name}**."
    return await channel.send(content=member.mention, embed=embed, file=file)


def render_welcome_message(template: str, user: str, server: str) -> str:
    substitutions = {"user": user, "server": server}
    content = re.sub(r"\{(user|server)\}", lambda match: substitutions[match.group(1)], template)
    encoded = content.encode("utf-16-le")
    return content if len(encoded) <= 4000 else encoded[:3998].decode("utf-16-le", errors="ignore") + "…"
