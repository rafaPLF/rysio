from __future__ import annotations

from io import BytesIO
from pathlib import Path

import discord
from PIL import Image, ImageDraw, ImageFilter, ImageFont


WELCOME_STYLE_NEON = "neon_card"
WELCOME_STYLE_RYSIO = "rysio_card"
WELCOME_STYLE_SERVER = "server_logo_card"
RYSIO_ART_PATH = Path(__file__).resolve().parents[3] / "assets" / "welcome" / "rysioohnebg.png"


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


def _fit_text(draw: ImageDraw.ImageDraw, text: str, *, max_width: int, start_size: int, bold: bool = False):
    size = start_size
    while size >= 28:
        font = _load_font(size, bold=bold)
        bbox = draw.textbbox((0, 0), text, font=font)
        width = bbox[2] - bbox[0]
        if width <= max_width:
            return font
        size -= 2
    return _load_font(28, bold=bold)


async def build_welcome_card(member: discord.Member, *, guild_name: str, member_count: int, language: str = "de") -> BytesIO:
    width, height = 1200, 540
    canvas = Image.new("RGBA", (width, height), (22, 28, 41, 255))
    draw = ImageDraw.Draw(canvas)

    # Background glow and accents
    accent = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    accent_draw = ImageDraw.Draw(accent)
    accent_draw.rounded_rectangle((105, 115, 500, 430), radius=52, fill=(36, 116, 216, 220))
    accent_draw.rounded_rectangle((730, 175, 1085, 485), radius=52, fill=(0, 212, 255, 220))
    accent = accent.filter(ImageFilter.GaussianBlur(8))
    canvas.alpha_composite(accent)

    # Main card
    card_bounds = (185, 95, 1015, 455)
    draw.rounded_rectangle(card_bounds, radius=58, fill=(29, 34, 39, 246))
    draw.rounded_rectangle((435, 112, 765, 160), radius=18, fill=(66, 71, 76, 255))

    badge_font = _load_font(26, bold=True)
    if language.lower().startswith("pl"):
        badge_text = f"Członek #{member_count}"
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
    avatar_border_mask = Image.new("L", (188, 188), 0)
    ImageDraw.Draw(avatar_border_mask).ellipse((0, 0, 187, 187), fill=255)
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


def _load_rysio_art(size: tuple[int, int]) -> Image.Image | None:
    if not RYSIO_ART_PATH.exists():
        return None
    try:
        image = Image.open(RYSIO_ART_PATH).convert("RGBA")
        image.thumbnail(size, Image.Resampling.LANCZOS)
        return image
    except OSError:
        return None


async def _load_guild_icon(guild: discord.Guild, size: tuple[int, int]) -> Image.Image | None:
    if guild.icon is None:
        return None
    try:
        icon_bytes = await guild.icon.replace(size=512).read()
        image = Image.open(BytesIO(icon_bytes)).convert("RGBA")
        image.thumbnail(size, Image.Resampling.LANCZOS)
        return image
    except (discord.HTTPException, OSError):
        return None


async def build_rysio_welcome_card(member: discord.Member, *, guild_name: str, member_count: int, language: str = "de") -> BytesIO:
    width, height = 1200, 540
    canvas = Image.new("RGBA", (width, height), (13, 19, 30, 255))
    draw = ImageDraw.Draw(canvas)

    # Blue atmospheric background.
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    glow_draw.ellipse((-80, -120, 560, 520), fill=(44, 121, 255, 150))
    glow_draw.ellipse((690, -80, 1290, 520), fill=(0, 205, 255, 110))
    glow_draw.ellipse((250, 260, 920, 760), fill=(17, 51, 115, 130))
    glow = glow.filter(ImageFilter.GaussianBlur(36))
    canvas.alpha_composite(glow)

    # Frame and panels.
    draw.rounded_rectangle((72, 68, 1128, 472), radius=48, fill=(19, 27, 40, 230), outline=(102, 164, 255, 60), width=2)
    draw.rounded_rectangle((112, 104, 540, 438), radius=38, fill=(14, 20, 31, 235))
    draw.rounded_rectangle((574, 104, 1088, 438), radius=38, fill=(23, 32, 47, 235))

    badge_font = _load_font(24, bold=True)
    if language.lower().startswith("pl"):
        badge_text = f"Członek #{member_count}"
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
        art_x = 166 + (320 - art.width) // 2
        art_y = 112 + (320 - art.height) // 2
        art_glow = Image.new("RGBA", (370, 370), (0, 0, 0, 0))
        art_glow_draw = ImageDraw.Draw(art_glow)
        art_glow_draw.ellipse((22, 22, 348, 348), fill=(44, 132, 255, 120))
        art_glow = art_glow.filter(ImageFilter.GaussianBlur(18))
        canvas.alpha_composite(art_glow, (86, 92))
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


async def build_server_logo_welcome_card(
    member: discord.Member,
    *,
    guild_name: str,
    member_count: int,
    language: str = "de",
) -> BytesIO:
    width, height = 1200, 540
    canvas = Image.new("RGBA", (width, height), (8, 13, 22, 255))
    draw = ImageDraw.Draw(canvas)

    background = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bg_draw = ImageDraw.Draw(background)
    bg_draw.ellipse((-180, -150, 520, 560), fill=(0, 183, 255, 120))
    bg_draw.ellipse((720, -180, 1360, 420), fill=(48, 98, 255, 110))
    bg_draw.ellipse((120, 250, 1120, 820), fill=(10, 35, 76, 130))
    background = background.filter(ImageFilter.GaussianBlur(46))
    canvas.alpha_composite(background)

    draw.rounded_rectangle((72, 68, 1128, 472), radius=56, fill=(13, 19, 31, 236), outline=(92, 149, 255, 84), width=2)
    draw.rounded_rectangle((96, 92, 510, 448), radius=44, fill=(9, 14, 24, 236))
    draw.rounded_rectangle((540, 92, 1102, 448), radius=44, fill=(18, 26, 40, 228))
    draw.rounded_rectangle((562, 118, 1040, 156), radius=18, fill=(24, 37, 58, 220))
    draw.rounded_rectangle((562, 370, 1060, 410), radius=18, fill=(23, 35, 54, 190))

    badge_font = _load_font(24, bold=True)
    if language.lower().startswith("pl"):
        badge_text = f"CzÅ‚onek #{member_count}"
        headline = f"Witamy {member.display_name}"
        subline = "wita CiÄ™ na serwerze"
        footer_text = "Twoja spoÅ‚ecznoÅ›Ä‡ jest gotowa."
    elif language.lower().startswith("en"):
        badge_text = f"Member #{member_count}"
        headline = f"Welcome {member.display_name}"
        subline = "welcomes you to the server"
        footer_text = "Your community is ready."
    else:
        badge_text = f"Mitglied #{member_count}"
        headline = f"Willkommen {member.display_name}"
        subline = "heißt dich auf dem Server willkommen"
        footer_text = "Dein Platz in der Community ist bereit."

    draw.rounded_rectangle((452, 76, 748, 122), radius=18, fill=(39, 52, 75, 228))
    badge_bbox = draw.textbbox((0, 0), badge_text, font=badge_font)
    badge_width = badge_bbox[2] - badge_bbox[0]
    draw.text(((width - badge_width) / 2, 86), badge_text, font=badge_font, fill=(241, 246, 255, 255))

    guild_icon = await _load_guild_icon(member.guild, (290, 290))
    if guild_icon is None:
        guild_icon = _load_rysio_art((290, 290))

    if guild_icon is not None:
        glow = Image.new("RGBA", (380, 380), (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow)
        glow_draw.ellipse((22, 22, 358, 358), fill=(74, 153, 255, 120))
        glow = glow.filter(ImageFilter.GaussianBlur(28))
        canvas.alpha_composite(glow, (102, 84))

        icon_frame = Image.new("RGBA", (332, 332), (0, 0, 0, 0))
        icon_mask = Image.new("L", (332, 332), 0)
        ImageDraw.Draw(icon_mask).ellipse((0, 0, 331, 331), fill=255)
        ImageDraw.Draw(icon_frame).ellipse((0, 0, 331, 331), fill=(8, 13, 21, 255))
        icon_x = (332 - guild_icon.width) // 2
        icon_y = (332 - guild_icon.height) // 2
        icon_frame.alpha_composite(guild_icon, (icon_x, icon_y))
        border = Image.new("RGBA", (356, 356), (0, 0, 0, 0))
        border_draw = ImageDraw.Draw(border)
        border_draw.ellipse((0, 0, 355, 355), fill=(233, 241, 255, 255))
        border_draw.ellipse((12, 12, 343, 343), fill=(9, 15, 24, 255))
        border.alpha_composite(icon_frame, (12, 12))
        canvas.alpha_composite(border, (112, 96))
    else:
        placeholder_font = _load_font(38, bold=True)
        draw.rounded_rectangle((156, 132, 450, 426), radius=40, fill=(30, 45, 69, 255))
        draw.text((226, 245), "SERVER", font=placeholder_font, fill=(233, 240, 255, 255))

    avatar_bytes = await member.display_avatar.replace(size=256).read()
    avatar = Image.open(BytesIO(avatar_bytes)).convert("RGBA").resize((124, 124))
    avatar_mask = Image.new("L", (124, 124), 0)
    ImageDraw.Draw(avatar_mask).ellipse((0, 0, 123, 123), fill=255)
    avatar.putalpha(avatar_mask)

    avatar_border = Image.new("RGBA", (144, 144), (0, 0, 0, 0))
    avatar_border_draw = ImageDraw.Draw(avatar_border)
    avatar_border_draw.ellipse((0, 0, 143, 143), fill=(240, 246, 255, 255))
    avatar_border_draw.ellipse((10, 10, 133, 133), fill=(14, 20, 32, 255))
    avatar_border.alpha_composite(avatar, (10, 10))
    canvas.alpha_composite(avatar_border, (880, 160))

    accent_font = _load_font(22, bold=True)
    accent_text = "PREMIUM SERVER WELCOME"
    accent_bbox = draw.textbbox((0, 0), accent_text, font=accent_font)
    accent_width = accent_bbox[2] - accent_bbox[0]
    draw.text((582 + (438 - accent_width) / 2, 125), accent_text, font=accent_font, fill=(123, 188, 255, 255))

    headline_font = _fit_text(draw, headline, max_width=440, start_size=52, bold=True)
    headline_bbox = draw.textbbox((0, 0), headline, font=headline_font)
    headline_width = headline_bbox[2] - headline_bbox[0]
    draw.text((578 + (448 - headline_width) / 2, 210), headline, font=headline_font, fill=(249, 251, 255, 255))

    sub_font = _load_font(24, bold=False)
    sub_bbox = draw.textbbox((0, 0), subline, font=sub_font)
    sub_width = sub_bbox[2] - sub_bbox[0]
    draw.text((578 + (448 - sub_width) / 2, 278), subline, font=sub_font, fill=(173, 200, 245, 255))

    guild_font = _fit_text(draw, guild_name, max_width=448, start_size=48, bold=True)
    guild_bbox = draw.textbbox((0, 0), guild_name, font=guild_font)
    guild_width = guild_bbox[2] - guild_bbox[0]
    draw.text((578 + (448 - guild_width) / 2, 324), guild_name, font=guild_font, fill=(255, 255, 255, 255))

    footer_font = _load_font(20, bold=False)
    footer_bbox = draw.textbbox((0, 0), footer_text, font=footer_font)
    footer_width = footer_bbox[2] - footer_bbox[0]
    draw.text((578 + (448 - footer_width) / 2, 380), footer_text, font=footer_font, fill=(156, 178, 210, 255))

    divider_y = 430
    draw.line((576, divider_y, 1008, divider_y), fill=(76, 112, 165, 120), width=2)

    tag_font = _load_font(18, bold=True)
    guild_tag = "SERVER BRANDING"
    tag_bbox = draw.textbbox((0, 0), guild_tag, font=tag_font)
    tag_width = tag_bbox[2] - tag_bbox[0]
    draw.text((578 + (448 - tag_width) / 2, 398), guild_tag, font=tag_font, fill=(108, 165, 255, 255))

    output = BytesIO()
    canvas.save(output, format="PNG")
    output.seek(0)
    return output


async def send_welcome_message(bot: discord.Client, member: discord.Member, *, channel: discord.TextChannel, style: str = "rysio_card") -> discord.Message:
    member_count = member.guild.member_count or 0
    language = await bot.guild_config.get_language(  # type: ignore[attr-defined]
        bot.database,
        member.guild.id,
    )
    if style == WELCOME_STYLE_SERVER:
        image = await build_server_logo_welcome_card(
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
    if language.lower().startswith("pl"):
        embed.description = f"{member.mention} witaj na **{member.guild.name}**."
    elif language.lower().startswith("en"):
        embed.description = f"{member.mention} welcome to **{member.guild.name}**."
    else:
        embed.description = f"{member.mention} willkommen auf **{member.guild.name}**."
    return await channel.send(content=member.mention, embed=embed, file=file)
