from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path

import discord
from PIL import Image, ImageDraw, ImageFont, ImageOps


WELCOME_STYLE_NEON = "neon_card"
WELCOME_STYLE_RYSIO = "rysio_card"
WELCOME_STYLE_SUKRU = "sukru_card"
WELCOME_STYLE_MADANINE = "madanine_card"
PREMIUM_WELCOME_STYLES = frozenset({WELCOME_STYLE_SUKRU, WELCOME_STYLE_MADANINE})
ASSET_ROOT = Path(__file__).resolve().parents[2] / "assets" / "welcome"
RYSIO_ART_PATH = ASSET_ROOT / "rysioohnebg.png"
RYSIO_BACKGROUND_PATH = ASSET_ROOT / "rysio-orbit.webp"
NEON_BACKGROUND_PATH = ASSET_ROOT / "neon-ribbons.webp"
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


def _trim_transparent_edges(image: Image.Image) -> Image.Image:
    if image.mode != "RGBA":
        image = image.convert("RGBA")
    alpha = image.getchannel("A")
    bbox = alpha.getbbox()
    if bbox is None:
        return image
    return image.crop(bbox)


async def _build_standard_welcome_card(
    member: discord.Member,
    *,
    guild_name: str,
    member_count: int,
    language: str,
    branded: bool,
) -> BytesIO:
    background_path = RYSIO_BACKGROUND_PATH if branded else NEON_BACKGROUND_PATH
    with Image.open(background_path) as background:
        canvas = ImageOps.fit(background.convert("RGBA"), (1200, 540), method=Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(canvas)
    accent = "#a9ceff" if branded else "#f2acf8"
    x = 542
    greeting, member_label = _welcome_labels(language)
    _draw_fitted_text(draw, guild_name, x=x, y=88, max_width=595, color=accent, start_size=30)
    draw.text((x, 156), greeting, font=_load_font(42, bold=True), fill="#e1e9fa", anchor="lt")
    _draw_fitted_text(draw, member.display_name, x=x, y=218, max_width=595, color="#f8fbff", start_size=74)
    draw.line((x, 320, 1137, 320), fill="#395984" if branded else "#573e66", width=2)

    if branded:
        with Image.open(RYSIO_ART_PATH) as source:
            emblem = _trim_transparent_edges(source)
        emblem.thumbnail((340, 340), Image.Resampling.LANCZOS)
        canvas.alpha_composite(emblem, (316 - emblem.width // 2, 270 - emblem.height // 2))
        await _draw_member_avatar(canvas, member, x=x, y=350, border="#587eb1", size=88)
    else:
        await _draw_member_avatar(canvas, member, x=142, y=139, border="#f3a5f8", size=252)

    if member_count > 0:
        badge = f"{member_label} #{member_count}"
        badge_font = _load_font(28, bold=True)
        badge_x = x + 120 if branded else x
        badge_y = 394
        badge_width = draw.textlength(badge, font=badge_font) + 52
        draw.rounded_rectangle(
            (badge_x, badge_y - 27, badge_x + badge_width, badge_y + 27),
            radius=27, fill="#192d50" if branded else "#32203f",
        )
        draw.text((badge_x + 26, badge_y), badge, font=badge_font, fill="#f3f5ff", anchor="lm")

    output = BytesIO()
    canvas.convert("RGB").save(output, "PNG", optimize=True)
    output.seek(0)
    return output


async def build_welcome_card(
    member: discord.Member, *, guild_name: str, member_count: int, language: str = "de",
) -> BytesIO:
    return await _build_standard_welcome_card(
        member, guild_name=guild_name, member_count=member_count, language=language, branded=False,
    )


async def build_rysio_welcome_card(
    member: discord.Member, *, guild_name: str, member_count: int, language: str = "de",
) -> BytesIO:
    return await _build_standard_welcome_card(
        member, guild_name=guild_name, member_count=member_count, language=language, branded=True,
    )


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

    greeting, member_label = _welcome_labels(language)
    draw.rounded_rectangle((14, 14, 1185, 525), radius=20, outline="#77764e", width=2)
    draw.text((x, 84), "SÜKRÜ", font=_load_font(37, bold=True), fill=gold, anchor="lt")
    draw.line((x, 145, 1128, 145), fill="#77764e", width=2)
    draw.text((x, 181), greeting, font=_load_font(42, bold=True), fill=gold, anchor="lt")
    _draw_fitted_text(draw, member.display_name, x=x, y=247, max_width=486, color=cream)
    await _draw_member_avatar(canvas, member, x=x, y=352, border=gold)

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


def _welcome_labels(language: str) -> tuple[str, str]:
    locale = language.lower().split("-")[0]
    return {
        "en": ("Welcome!", "Member"),
        "pl": ("Witaj!", "Członek"),
    }.get(locale, ("Willkommen!", "Mitglied"))


def _draw_fitted_text(
    draw: ImageDraw.ImageDraw, name: str, *, x: int, y: int, max_width: int, color: str, start_size: int = 68,
) -> None:
    font = _fit_text(draw, name, max_width=max_width, start_size=start_size, bold=True)
    if draw.textlength(name, font=font) > max_width:
        while draw.textlength(name + "…", font=font) > max_width:
            name = name[:-1]
        name += "…"
    draw.text((x, y), name, font=font, fill=color, anchor="lt")


async def _draw_member_avatar(
    canvas: Image.Image, member: discord.Member, *, x: int, y: int, border: str, size: int = 102,
) -> None:
    avatar_bytes = await member.display_avatar.replace(size=256).read()
    with Image.open(BytesIO(avatar_bytes)) as source:
        avatar = ImageOps.fit(source.convert("RGB"), (size, size))
    mask = Image.new("L", (size, size))
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    ImageDraw.Draw(canvas).ellipse((x - 6, y - 6, x + size + 5, y + size + 5), fill=border)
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

    greeting, member_label = _welcome_labels(language)
    draw.text((558, 81), "MADANINE", font=_load_font(30, bold=True), fill="#236140", anchor="lt")
    draw.text((766, 84), "COMMUNITY", font=_load_font(23, bold=True), fill="#713345", anchor="lt")
    draw.line((558, 137, 1134, 137), fill="#edcba8", width=3)
    draw.text((558, 170), greeting, font=_load_font(47, bold=True), fill="#954124", anchor="lt")

    _draw_fitted_text(draw, member.display_name, x=558, y=238, max_width=572, color=ink)
    await _draw_member_avatar(canvas, member, x=558, y=352, border="#d77235")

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
    style: str = WELCOME_STYLE_RYSIO,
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
    elif style == WELCOME_STYLE_NEON:
        image = await build_welcome_card(
            member,
            guild_name=member.guild.name,
            member_count=member_count,
            language=language,
        )
    else:
        image = await build_rysio_welcome_card(
            member,
            guild_name=member.guild.name,
            member_count=member_count,
            language=language,
        )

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
