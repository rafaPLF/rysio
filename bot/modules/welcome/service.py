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
SUKRU_ART_PATH = ASSET_ROOT / "sukru_logo.png"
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


def _load_sukru_art(size: tuple[int, int]) -> Image.Image | None:
    if not SUKRU_ART_PATH.exists():
        return None
    try:
        image = Image.open(SUKRU_ART_PATH).convert("RGBA")
        image = _trim_transparent_edges(image)
        image.thumbnail(size, Image.Resampling.LANCZOS)
        return image
    except OSError:
        return None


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
    guild_name: str,
    member_count: int,
    language: str = "de",
) -> BytesIO:
    width, height = 1200, 540
    canvas = Image.new("RGBA", (width, height), (19, 12, 7, 255))
    draw = ImageDraw.Draw(canvas)

    background = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bg_draw = ImageDraw.Draw(background)
    bg_draw.ellipse((-160, -120, 520, 520), fill=(255, 174, 32, 135))
    bg_draw.ellipse((640, -120, 1320, 520), fill=(86, 210, 55, 115))
    bg_draw.ellipse((120, 280, 1100, 820), fill=(156, 58, 10, 165))
    bg_draw.rounded_rectangle((70, 70, 1130, 470), radius=60, fill=(16, 10, 8, 140))
    background = background.filter(ImageFilter.GaussianBlur(34))
    canvas.alpha_composite(background)

    draw.rounded_rectangle((72, 72, 1128, 468), radius=56, fill=(26, 16, 11, 236), outline=(239, 178, 78, 108), width=2)
    draw.rounded_rectangle((112, 104, 522, 436), radius=42, fill=(14, 11, 8, 236))
    draw.rounded_rectangle((552, 104, 1088, 436), radius=42, fill=(30, 20, 14, 228))
    draw.rounded_rectangle((454, 82, 746, 124), radius=18, fill=(79, 62, 44, 228))

    badge_font = _load_font(24, bold=True)
    if language.lower().startswith("pl"):
        badge_text = f"Czlonek #{member_count}"
        headline = f"Witamy {member.display_name}"
        subline = "jest teraz na serwerze"
    elif language.lower().startswith("en"):
        badge_text = f"Member #{member_count}"
        headline = f"Welcome {member.display_name}"
        subline = "is now on the server"
    else:
        badge_text = f"Mitglied #{member_count}"
        headline = f"Willkommen {member.display_name}"
        subline = "ist jetzt auf dem Server"

    badge_bbox = draw.textbbox((0, 0), badge_text, font=badge_font)
    badge_width = badge_bbox[2] - badge_bbox[0]
    draw.text(((width - badge_width) / 2, 87), badge_text, font=badge_font, fill=(255, 245, 219, 255))

    sukru_art = _load_sukru_art((304, 304))
    if sukru_art is not None:
        art_glow = Image.new("RGBA", (390, 390), (0, 0, 0, 0))
        art_glow_draw = ImageDraw.Draw(art_glow)
        art_glow_draw.ellipse((16, 16, 374, 374), fill=(255, 190, 42, 110))
        art_glow_draw.ellipse((82, 82, 326, 326), fill=(70, 181, 54, 95))
        art_glow = art_glow.filter(ImageFilter.GaussianBlur(24))
        canvas.alpha_composite(art_glow, (92, 78))

        art_card = Image.new("RGBA", (336, 336), (0, 0, 0, 0))
        art_card_draw = ImageDraw.Draw(art_card)
        art_card_draw.rounded_rectangle((0, 0, 335, 335), radius=34, fill=(17, 19, 14, 255))
        halo = Image.new("RGBA", (336, 336), (0, 0, 0, 0))
        halo_draw = ImageDraw.Draw(halo)
        halo_draw.ellipse((34, 18, 302, 286), fill=(255, 201, 64, 130))
        halo = halo.filter(ImageFilter.GaussianBlur(18))
        art_card.alpha_composite(halo)
        art_x = (336 - sukru_art.width) // 2
        art_y = (336 - sukru_art.height) // 2
        art_card.alpha_composite(sukru_art, (art_x, art_y))

        art_frame = Image.new("RGBA", (360, 360), (0, 0, 0, 0))
        art_frame_draw = ImageDraw.Draw(art_frame)
        art_frame_draw.rounded_rectangle((0, 0, 359, 359), radius=40, fill=(40, 25, 16, 255))
        art_frame_draw.rounded_rectangle((12, 12, 347, 347), radius=36, fill=(13, 10, 8, 255))
        art_frame.alpha_composite(art_card, (12, 12))
        canvas.alpha_composite(art_frame, (122, 90))
    else:
        placeholder_font = _load_font(38, bold=True)
        draw.rounded_rectangle((148, 132, 468, 420), radius=40, fill=(39, 23, 14, 255))
        draw.text((228, 246), "SUKRU", font=placeholder_font, fill=(255, 236, 188, 255))

    avatar_bytes = await member.display_avatar.replace(size=256).read()
    avatar = Image.open(BytesIO(avatar_bytes)).convert("RGBA").resize((124, 124))
    avatar_mask = Image.new("L", (124, 124), 0)
    ImageDraw.Draw(avatar_mask).ellipse((0, 0, 123, 123), fill=255)
    avatar.putalpha(avatar_mask)

    avatar_border = Image.new("RGBA", (144, 144), (0, 0, 0, 0))
    avatar_border_draw = ImageDraw.Draw(avatar_border)
    avatar_border_draw.ellipse((0, 0, 143, 143), fill=(255, 245, 224, 255))
    avatar_border_draw.ellipse((10, 10, 133, 133), fill=(31, 20, 13, 255))
    avatar_border.alpha_composite(avatar, (10, 10))
    right_panel_center_x = (552 + 1088) // 2
    avatar_left = right_panel_center_x - (144 // 2)
    canvas.alpha_composite(avatar_border, (avatar_left, 144))

    accent_font = _load_font(22, bold=True)
    accent_text = "SUKRU CARD"
    accent_bbox = draw.textbbox((0, 0), accent_text, font=accent_font)
    accent_width = accent_bbox[2] - accent_bbox[0]
    draw.text((590 + (430 - accent_width) / 2, 126), accent_text, font=accent_font, fill=(255, 187, 84, 255))

    headline_font = _fit_text(draw, headline, max_width=430, start_size=52, bold=True)
    headline_bbox = draw.textbbox((0, 0), headline, font=headline_font)
    headline_width = headline_bbox[2] - headline_bbox[0]
    draw.text((590 + (430 - headline_width) / 2, 286), headline, font=headline_font, fill=(255, 249, 241, 255))

    sub_font = _load_font(25, bold=True)
    sub_bbox = draw.textbbox((0, 0), subline, font=sub_font)
    sub_width = sub_bbox[2] - sub_bbox[0]
    draw.text((590 + (430 - sub_width) / 2, 346), subline, font=sub_font, fill=(245, 204, 127, 255))

    guild_font = _fit_text(draw, guild_name, max_width=430, start_size=50, bold=True)
    guild_bbox = draw.textbbox((0, 0), guild_name, font=guild_font)
    guild_width = guild_bbox[2] - guild_bbox[0]
    draw.text((590 + (430 - guild_width) / 2, 390), guild_name, font=guild_font, fill=(255, 255, 255, 255))

    output = BytesIO()
    canvas.save(output, format="PNG")
    output.seek(0)
    return output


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

    locale = language.lower().split("-")[0]
    greeting, member_label = {
        "en": ("Welcome!", "Member"),
        "pl": ("Witaj!", "Członek"),
    }.get(locale, ("Willkommen!", "Mitglied"))
    draw.text((558, 81), "MADANINE", font=_load_font(30, bold=True), fill="#236140", anchor="lt")
    draw.text((766, 84), "COMMUNITY", font=_load_font(23, bold=True), fill="#713345", anchor="lt")
    draw.line((558, 137, 1134, 137), fill="#edcba8", width=3)
    draw.text((558, 170), greeting, font=_load_font(47, bold=True), fill="#954124", anchor="lt")

    name = member.display_name
    font = _fit_text(draw, name, max_width=572, start_size=68, bold=True)
    if draw.textlength(name, font=font) > 572:
        while draw.textlength(name + "…", font=font) > 572:
            name = name[:-1]
        name += "…"
    draw.text((558, 238), name, font=font, fill=ink, anchor="lt")

    avatar_bytes = await member.display_avatar.replace(size=256).read()
    with Image.open(BytesIO(avatar_bytes)) as source:
        avatar = ImageOps.fit(source.convert("RGB"), (102, 102))
    mask = Image.new("L", (102, 102))
    ImageDraw.Draw(mask).ellipse((0, 0, 101, 101), fill=255)
    draw.ellipse((552, 346, 665, 459), fill="#d77235")
    canvas.paste(avatar, (558, 352), mask)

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
        image = await build_sukru_welcome_card(
            member,
            guild_name=member.guild.name,
            member_count=member_count,
            language=language,
        )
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
