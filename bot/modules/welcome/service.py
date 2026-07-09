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
    canvas = Image.new("RGBA", (width, height), (10, 15, 24, 255))
    draw = ImageDraw.Draw(canvas)

    background = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bg_draw = ImageDraw.Draw(background)
    bg_draw.ellipse((-140, -120, 540, 520), fill=(0, 173, 239, 130))
    bg_draw.ellipse((660, -160, 1300, 440), fill=(52, 100, 255, 120))
    bg_draw.ellipse((180, 260, 1080, 760), fill=(12, 40, 87, 110))
    background = background.filter(ImageFilter.GaussianBlur(40))
    canvas.alpha_composite(background)

    draw.rounded_rectangle((78, 72, 1122, 468), radius=54, fill=(16, 22, 34, 234), outline=(92, 149, 255, 78), width=2)
    draw.rounded_rectangle((112, 106, 530, 434), radius=42, fill=(11, 16, 27, 232))
    draw.rounded_rectangle((566, 106, 1088, 434), radius=42, fill=(21, 29, 43, 228))

    badge_font = _load_font(24, bold=True)
    if language.lower().startswith("pl"):
        badge_text = f"CzÅ‚onek #{member_count}"
        headline = f"Witamy {member.display_name}"
        subline = "w Twojej spoÅ‚ecznoÅ›ci"
    elif language.lower().startswith("en"):
        badge_text = f"Member #{member_count}"
        headline = f"Welcome {member.display_name}"
        subline = "to your community"
    else:
        badge_text = f"Mitglied #{member_count}"
        headline = f"Willkommen {member.display_name}"
        subline = "in deiner Community"

    draw.rounded_rectangle((450, 84, 750, 126), radius=16, fill=(42, 55, 77, 220))
    badge_bbox = draw.textbbox((0, 0), badge_text, font=badge_font)
    badge_width = badge_bbox[2] - badge_bbox[0]
    draw.text(((width - badge_width) / 2, 92), badge_text, font=badge_font, fill=(241, 246, 255, 255))

    guild_icon = await _load_guild_icon(member.guild, (300, 300))
    if guild_icon is None:
        guild_icon = _load_rysio_art((300, 300))

    if guild_icon is not None:
        glow = Image.new("RGBA", (360, 360), (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow)
        glow_draw.ellipse((24, 24, 336, 336), fill=(65, 143, 255, 125))
        glow = glow.filter(ImageFilter.GaussianBlur(24))
        canvas.alpha_composite(glow, (126, 92))

        icon_frame = Image.new("RGBA", (320, 320), (0, 0, 0, 0))
        icon_mask = Image.new("L", (320, 320), 0)
        ImageDraw.Draw(icon_mask).ellipse((0, 0, 319, 319), fill=255)
        ImageDraw.Draw(icon_frame).ellipse((0, 0, 319, 319), fill=(8, 13, 21, 255))
        icon_x = (320 - guild_icon.width) // 2
        icon_y = (320 - guild_icon.height) // 2
        icon_frame.alpha_composite(guild_icon, (icon_x, icon_y))
        border = Image.new("RGBA", (344, 344), (0, 0, 0, 0))
        border_draw = ImageDraw.Draw(border)
        border_draw.ellipse((0, 0, 343, 343), fill=(230, 240, 255, 255))
        border_draw.ellipse((12, 12, 331, 331), fill=(9, 15, 24, 255))
        border.alpha_composite(icon_frame, (12, 12))
        canvas.alpha_composite(border, (134, 98))
    else:
        placeholder_font = _load_font(38, bold=True)
        draw.rounded_rectangle((170, 145, 468, 394), radius=34, fill=(32, 46, 68, 255))
        draw.text((255, 245), "SERVER", font=placeholder_font, fill=(233, 240, 255, 255))

    avatar_bytes = await member.display_avatar.replace(size=256).read()
    avatar = Image.open(BytesIO(avatar_bytes)).convert("RGBA").resize((138, 138))
    avatar_mask = Image.new("L", (138, 138), 0)
    ImageDraw.Draw(avatar_mask).ellipse((0, 0, 137, 137), fill=255)
    avatar.putalpha(avatar_mask)

    avatar_border = Image.new("RGBA", (158, 158), (0, 0, 0, 0))
    avatar_border_draw = ImageDraw.Draw(avatar_border)
    avatar_border_draw.ellipse((0, 0, 157, 157), fill=(240, 246, 255, 255))
    avatar_border_draw.ellipse((10, 10, 147, 147), fill=(14, 20, 32, 255))
    avatar_border.alpha_composite(avatar, (10, 10))
    canvas.alpha_composite(avatar_border, (760, 132))

    accent_font = _load_font(24, bold=True)
    draw.text((656, 154), "PREMIUM WELCOME", font=accent_font, fill=(119, 183, 255, 255))

    headline_font = _fit_text(draw, headline, max_width=390, start_size=54, bold=True)
    headline_bbox = draw.textbbox((0, 0), headline, font=headline_font)
    headline_width = headline_bbox[2] - headline_bbox[0]
    draw.text((632 + (390 - headline_width) / 2, 244), headline, font=headline_font, fill=(249, 251, 255, 255))

    sub_font = _load_font(28, bold=True)
    sub_bbox = draw.textbbox((0, 0), subline, font=sub_font)
    sub_width = sub_bbox[2] - sub_bbox[0]
    draw.text((632 + (390 - sub_width) / 2, 312), subline, font=sub_font, fill=(182, 209, 255, 255))

    guild_font = _fit_text(draw, guild_name, max_width=390, start_size=36, bold=True)
    guild_bbox = draw.textbbox((0, 0), guild_name, font=guild_font)
    guild_width = guild_bbox[2] - guild_bbox[0]
    draw.text((632 + (390 - guild_width) / 2, 362), guild_name, font=guild_font, fill=(255, 255, 255, 255))

    helper_font = _load_font(22, bold=False)
    helper_text = member.guild.description or "Individuelle Welcome-Card mit Server-Branding."
    helper_text = helper_text[:72]
    helper_bbox = draw.textbbox((0, 0), helper_text, font=helper_font)
    helper_width = helper_bbox[2] - helper_bbox[0]
    draw.text((632 + (390 - helper_width) / 2, 408), helper_text, font=helper_font, fill=(157, 176, 210, 255))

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
