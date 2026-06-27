import calendar
import io
from datetime import date, datetime
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .config import ImageConstants


def create_fallback_bg() -> bytes:
    """创建一张渐变色背景作为最终备用"""
    C = ImageConstants
    W, H = C.CARD_WIDTH, int(C.CARD_WIDTH * 0.6)  # 保持常见比例
    img = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(img)

    start_color = (60, 60, 80)
    end_color = (30, 30, 50)

    for y in range(H):
        r = int(start_color[0] + (end_color[0] - start_color[0]) * y / H)
        g = int(start_color[1] + (end_color[1] - start_color[1]) * y / H)
        b = int(start_color[2] + (end_color[2] - start_color[2]) * y / H)
        draw.line([(0, y), (W, y)], fill=(r, g, b))

    with io.BytesIO() as img_byte_arr:
        img.save(img_byte_arr, format="PNG")
        return img_byte_arr.getvalue()


def _process_avatar_image(avatar_bytes: bytes, size: int) -> Image.Image:
    try:
        with Image.open(io.BytesIO(avatar_bytes)) as avatar_img:
            if getattr(avatar_img, "is_animated", False):
                try:
                    avatar_img.seek(0)
                except EOFError:
                    pass
            return avatar_img.convert("RGBA").resize(
                (size, size), Image.Resampling.LANCZOS
            )
    except Exception:
        # logger.error(f"Failed to process avatar image: {e}")
        default_avatar = Image.new("RGBA", (size, size), (200, 200, 200, 255))
        ImageDraw.Draw(default_avatar).ellipse(
            (size // 4, size // 4, 3 * size // 4, 3 * size // 4),
            fill=(100, 100, 100, 255),
        )
        return default_avatar


def generate_card_image_sync(
    user_data: dict,
    bg_image_bytes: bytes,
    avatar_image_bytes: bytes | None,
    font_path: str,
) -> bytes:
    C = ImageConstants
    with Image.open(io.BytesIO(bg_image_bytes)).convert("RGBA") as canvas:
        draw = ImageDraw.Draw(canvas)
        canvas_w, canvas_h = canvas.size
        scale = canvas_w / C.CARD_WIDTH

        font_main = ImageFont.truetype(
            str(font_path), max(14, int(C.CARD_MAIN_FONT_SIZE * scale))
        )
        font_sub = ImageFont.truetype(
            str(font_path), max(12, int(C.CARD_SUB_FONT_SIZE * scale))
        )
        font_tips = ImageFont.truetype(
            str(font_path), max(10, int(C.CARD_TIPS_FONT_SIZE * scale))
        )

        stroke, avatar_size, margin_m, margin_s = (
            max(1, int(2 * scale)),
            int(C.CARD_AVATAR_SIZE * scale),
            int(C.CARD_MARGIN_M * scale),
            int(C.CARD_MARGIN_S * scale),
        )
        if avatar_image_bytes:
            avatar_img = _process_avatar_image(avatar_image_bytes, avatar_size)
            mask = Image.new("L", (avatar_size, avatar_size), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, avatar_size, avatar_size), fill=255)
            canvas.paste(avatar_img, (margin_m, margin_m), mask)
            qq_text = f"QQ: {user_data['user_id']}"
            bbox = draw.textbbox((0, 0), qq_text, font=font_tips)
            qq_w = bbox[2] - bbox[0]
            qq_text_y = margin_m + avatar_size + int(10 * scale)
            draw.text(
                (margin_m + (avatar_size - qq_w) / 2, qq_text_y),
                qq_text,
                font=font_tips,
                fill=C.WHITE,
                stroke_width=1,
                stroke_fill=C.BLACK,
            )
        text_x, text_y = (
            margin_m + avatar_size + margin_s,
            margin_m + int(20 * scale),
        )
        draw.text(
            (text_x, text_y),
            user_data["nickname"],
            font=font_main,
            fill=C.WHITE,
            stroke_width=stroke,
            stroke_fill=C.BLACK,
        )
        draw.text(
            (text_x, text_y + font_main.size + int(15 * scale)),
            user_data["user_tips"],
            font=font_sub,
            fill=C.LIGHT_GREY,
            stroke_width=stroke,
            stroke_fill=C.BLACK,
        )
        stats_y, line_h = (
            margin_m + avatar_size + int(50 * scale) + font_tips.size,
            int(45 * scale),
        )
        stats = [
            f"连续签到: {user_data['CardContinuous']} 天",
            f"累计签到: {user_data['CardDay']} 天",
            f"本次获得: {user_data['addResonance']:.1f} 共鸣",
            f"当前总计: {user_data['CardResonance']:.1f} 共鸣",
        ]
        for i, text in enumerate(stats):
            draw.text(
                (margin_m, stats_y + i * line_h),
                text,
                font=font_sub,
                fill=C.WHITE,
                stroke_width=stroke,
                stroke_fill=C.BLACK,
            )
        time_str = datetime.fromtimestamp(user_data["display_time"]).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        draw.text(
            (canvas_w - margin_s, canvas_h - margin_s),
            f"签到时间: {time_str}",
            font=font_tips,
            fill="#C8C8C8",
            stroke_width=1,
            stroke_fill=C.BLACK,
            anchor="rs",
        )
        final_img = Image.new("RGB", canvas.size, C.WHITE)
        if canvas.mode == "RGBA":
            final_img.paste(canvas, mask=canvas.split()[3])
        else:
            final_img.paste(canvas)
        with io.BytesIO() as img_byte_arr:
            final_img.save(img_byte_arr, format="JPEG", quality=95)
            return img_byte_arr.getvalue()


def generate_calendar_image_sync(
    user_name: str,
    user_id: str,
    year: int,
    month: int,
    signed_dates: set,
    font_path: str,
) -> bytes:
    C = ImageConstants
    W, H = C.MONTH_CAL_WIDTH, C.MONTH_CAL_HEIGHT

    # Create a gradient background
    img = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(img)
    start_color = (230, 230, 250)
    end_color = (210, 210, 230)
    for y in range(H):
        r = int(start_color[0] + (end_color[0] - start_color[0]) * y / H)
        g = int(start_color[1] + (end_color[1] - start_color[1]) * y / H)
        b = int(start_color[2] + (end_color[2] - start_color[2]) * y / H)
        draw.line([(0, y), (W, y)], fill=(r, g, b))

    title = f"{user_name} ({user_id}) 的 {year}年 {month}月 签到日历"
    font_size = 32
    font = ImageFont.truetype(str(font_path), font_size)
    while font.getlength(title) > W - 60 and font_size > 10:
        font_size -= 1
        font = ImageFont.truetype(str(font_path), font_size)
    draw.text((W / 2, 40), title, font=font, fill=C.DARK_GREY, anchor="mt")
    font_m, font_s = (
        ImageFont.truetype(str(font_path), 24),
        ImageFont.truetype(str(font_path), 20),
    )
    total_days_in_month = calendar.monthrange(year, month)[1]
    stats_text = f"本月签到: {len(signed_dates)} / {total_days_in_month} 天"
    draw.text((W - 30, H - 30), stats_text, font=font_m, fill=C.GREY, anchor="rs")
    weekdays, cal, cell_w, cell_h, start_x, start_y = (
        ["一", "二", "三", "四", "五", "六", "日"],
        calendar.monthcalendar(year, month),
        100,
        70,
        50,
        100,
    )
    for i, day in enumerate(weekdays):
        bbox = draw.textbbox((0, 0), day, font=font_m)
        text_width = bbox[2] - bbox[0]
        text_x = (start_x + i * cell_w) + (cell_w - text_width) / 2
        draw.text((text_x, start_y), day, font=font_m, fill="#666")
    today = date.today()
    for r, week in enumerate(cal):
        for c, day_num in enumerate(week):
            if day_num == 0:
                continue
            x, y, day_str, text_fill = (
                start_x + c * cell_w,
                start_y + (r + 1) * cell_h,
                f"{year:04d}-{month:02d}-{day_num:02d}",
                C.BLACK,
            )
            if day_str in signed_dates:
                draw.ellipse(
                    [x + 15, y + 15, x + cell_w - 15, y + cell_h - 15],
                    fill=C.MONTH_CAL_SIGNED_COLOR,
                )
                text_fill = C.WHITE
            if year == today.year and month == today.month and day_num == today.day:
                draw.rectangle(
                    [x + 5, y + 5, x + cell_w - 5, y + cell_h - 5],
                    outline=C.MONTH_CAL_TODAY_BORDER_COLOR,
                    width=3,
                )
            draw.text(
                (x + cell_w / 2, y + cell_h / 2),
                str(day_num),
                font=font_s,
                fill=text_fill,
                anchor="mm",
            )
    with io.BytesIO() as img_byte_arr:
        img.save(img_byte_arr, format="JPEG", quality=95)
        return img_byte_arr.getvalue()


def generate_year_calendar_image_sync(
    user_name: str, user_id: str, year: int, signed_dates: set, font_path: str
) -> bytes:
    C = ImageConstants
    W, H = C.YEAR_CAL_WIDTH, C.YEAR_CAL_HEIGHT
    img = Image.new("RGB", (W, H), C.WHITE)
    draw = ImageDraw.Draw(img)
    title = f"{user_name} ({user_id}) 的 {year}年 签到总览"
    font_size = 40
    font = ImageFont.truetype(str(font_path), font_size)
    while font.getlength(title) > W - 60 and font_size > 10:
        font_size -= 1
        font = ImageFont.truetype(str(font_path), font_size)
    draw.text((W / 2, 40), title, font=font, fill="#222222", anchor="mt")
    font_m, font_s = (
        ImageFont.truetype(str(font_path), 20),
        ImageFont.truetype(str(font_path), 12),
    )
    total_days_in_year = 366 if calendar.isleap(year) else 365
    stats_text = f"本年签到: {len(signed_dates)} / {total_days_in_year} 天"
    draw.text((W - 40, H - 40), stats_text, font=font_m, fill=C.GREY, anchor="rs")
    TOP_MARGIN, _, month_w, month_h, pad_x, pad_y, today = (
        120,
        80,
        280,
        220,
        (W - 4 * 280) / 5,
        (H - 120 - 80 - 3 * 220) / 4,
        date.today(),
    )
    for month in range(1, 13):
        row, col = (month - 1) // 4, (month - 1) % 4
        start_x = pad_x + col * (month_w + pad_x)
        start_y = TOP_MARGIN + pad_y + row * (month_h + pad_y)

        draw.text(
            (start_x + month_w / 2, start_y - 20),
            f"{month}月",
            font=ImageFont.truetype(str(font_path), 16),
            fill="#222222",
            anchor="ms",
        )
        cal = calendar.monthcalendar(year, month)
        if not cal:
            continue
        cell_w, cell_h = (month_w / 7, (month_h - 40) / len(cal))
        for r, week in enumerate(cal):
            for c, day_num in enumerate(week):
                if day_num == 0:
                    continue
                cell_x, cell_y, day_str, text_fill = (
                    start_x + c * cell_w,
                    start_y + r * cell_h,
                    f"{year:04d}-{month:02d}-{day_num:02d}",
                    C.GREY,
                )
                if day_str in signed_dates:
                    draw.ellipse(
                        [
                            cell_x + 4,
                            cell_y + 4,
                            cell_x + cell_w - 4,
                            cell_y + cell_h - 4,
                        ],
                        fill=C.YEAR_CAL_SIGNED_COLOR,
                    )
                    text_fill = C.WHITE
                if year == today.year and month == today.month and day_num == today.day:
                    draw.rectangle(
                        [
                            cell_x + 2,
                            cell_y + 2,
                            cell_x + cell_w - 2,
                            cell_y + cell_h - 2,
                        ],
                        outline=C.YEAR_CAL_TODAY_BORDER_COLOR,
                        width=2,
                    )
                    if text_fill != C.WHITE:
                        text_fill = C.YEAR_CAL_TODAY_BORDER_COLOR
                draw.text(
                    (cell_x + cell_w / 2, cell_y + cell_h / 2),
                    str(day_num),
                    font=font_s,
                    fill=text_fill,
                    anchor="mm",
                )
    with io.BytesIO() as img_byte_arr:
        img.save(img_byte_arr, format="JPEG", quality=95)
        return img_byte_arr.getvalue()


def generate_help_image_sync(font_path: str) -> bytes:
    C, W, H, img = (
        ImageConstants,
        ImageConstants.HELP_WIDTH,
        ImageConstants.HELP_HEIGHT,
        Image.new("RGB", (ImageConstants.HELP_WIDTH, ImageConstants.HELP_HEIGHT)),
    )
    start_color, end_color = C.HELP_BG_START, C.HELP_BG_END
    for y in range(H):
        r, g, b = (
            int(start_color[0] + (end_color[0] - start_color[0]) * y / H),
            int(start_color[1] + (end_color[1] - start_color[1]) * y / H),
            int(start_color[2] + (end_color[2] - start_color[2]) * y / H),
        )
        ImageDraw.Draw(img).line([(0, y), (W, y)], fill=(r, g, b))
    draw, font_title, font_cmd, font_desc, font_ex, font_footer = (
        ImageDraw.Draw(img),
        ImageFont.truetype(str(font_path), 40),
        ImageFont.truetype(str(font_path), 24),
        ImageFont.truetype(str(font_path), 18),
        ImageFont.truetype(str(font_path), 16),
        ImageFont.truetype(str(font_path), 14),
    )
    draw.text(
        (W / 2, 60),
        "签到插件使用帮助",
        font=font_title,
        fill=C.HELP_TITLE_COLOR,
        anchor="mm",
    )
    help_data = [
        {
            "cmd": "/签到 (或 /打卡)",
            "desc": "每日签到，生成您的专属签到卡片。",
            "ex": None,
        },
        {
            "cmd": "/查询签到 [日期] [可选QQ号]",
            "desc": "查询您或指定用户的签到记录。",
            "ex": "示例: /查询签到 2024\n          /查询签到 2024-10 123456789",
        },
        {
            "cmd": "/签到排行 [日期]",
            "desc": "查看所有用户的签到排行榜。\n不加参数为总排行。",
            "ex": "示例: /签到排行 (总排行)\n          /签到排行 2024 (年排行)",
        },
        {"cmd": "/首次签到", "desc": "查询您第一次使用本插件签到的时间。", "ex": None},
        {
            "cmd": "/校准签到数据",
            "desc": "为数据库中所有用户修正累计和连续签到天数。\n当数据不一致时可使用此命令进行全局修复。",
            "ex": "注意: 此命令可能消耗较多资源，请勿频繁使用。",
        },
        {"cmd": "/签到帮助", "desc": "显示此帮助信息。", "ex": None},
    ]
    current_y, padding_x, box_radius = (120, 40, 15)
    for item in help_data:
        desc_height, cmd_h = (
            sum(
                (
                    draw.textbbox((0, 0), line, font=font_desc)[3]
                    - draw.textbbox((0, 0), line, font=font_desc)[1]
                )
                + 5
                for line in item["desc"].split("\n")
            ),
            draw.textbbox((0, 0), item["cmd"], font=font_cmd)[3]
            - draw.textbbox((0, 0), item["cmd"], font=font_cmd)[1],
        )
        ex_h = (
            sum(
                (
                    draw.textbbox((0, 0), line, font=font_ex)[3]
                    - draw.textbbox((0, 0), line, font=font_ex)[1]
                )
                + 5
                for line in item["ex"].split("\n")
            )
            if item["ex"]
            else 0
        )
        block_h, text_x = (cmd_h + desc_height + ex_h + 40, padding_x + 20)
        draw.rounded_rectangle(
            (padding_x, current_y, W - padding_x, current_y + block_h),
            radius=box_radius,
            fill=C.HELP_BOX_COLOR,
        )
        draw.text(
            (text_x, current_y + 20),
            item["cmd"],
            font=font_cmd,
            fill=C.HELP_CMD_COLOR,
        )
        desc_y = current_y + 20 + cmd_h + 10
        draw.text(
            (text_x, desc_y), item["desc"], font=font_desc, fill=C.HELP_DESC_COLOR
        )
        if item["ex"]:
            draw.text(
                (text_x, desc_y + desc_height + 5),
                item["ex"],
                font=font_ex,
                fill=C.HELP_EX_COLOR,
            )
        current_y += block_h + 20
    draw.text(
        (W / 2, H - 30),
        "由 AstrBot SignIn 插件生成 | Author: 樱小路娜娜",
        font=font_footer,
        fill=C.HELP_EX_COLOR,
        anchor="mm",
    )
    with io.BytesIO() as img_byte_arr:
        img.save(img_byte_arr, format="JPEG", quality=95)
        return img_byte_arr.getvalue()


def generate_ranking_image_sync(
    title: str,
    ranking_data: list[tuple[str, Any]],
    data_type: str,
    font_path: str,
) -> bytes:
    C = ImageConstants
    header_h, footer_h, line_h, padding, max_entries = (120, 60, 50, 50, 50)
    data_to_show = ranking_data[:max_entries]
    W, H = (800, header_h + len(data_to_show) * line_h + footer_h)

    # Use a solid light color background
    img = Image.new("RGB", (W, H), "#F7F9FC")
    draw = ImageDraw.Draw(img)

    font_title = ImageFont.truetype(str(font_path), 36)
    font_main = ImageFont.truetype(str(font_path), 22)
    font_footer = ImageFont.truetype(str(font_path), 16)

    # Use dark text for title
    draw.text((W / 2, 60), title, font=font_title, fill=C.DARK_GREY, anchor="mt")

    start_y = header_h
    for i, (name, value) in enumerate(data_to_show):
        current_y = start_y + i * line_h

        # Highlight top 3
        rank_str = f"#{i + 1}"
        rank_color = C.GREY  # Default rank color
        if i == 0:
            rank_color = "#FFD700"  # Gold
            rank_str = "🏆 " + rank_str
        elif i == 1:
            rank_color = "#C0C0C0"  # Silver
            rank_str = "🥈 " + rank_str
        elif i == 2:
            rank_color = "#CD7F32"  # Bronze
            rank_str = "🥉 " + rank_str

        draw.text((padding, current_y), rank_str, font=font_main, fill=rank_color)

        name_str = name if len(name) < 35 else name[:33] + "..."
        # Use darker text for better readability
        draw.text((padding + 90, current_y), name_str, font=font_main, fill=C.BLACK)

        value_str = f"{value} 天" if data_type == "count" else str(value)
        draw.text(
            (W - padding, current_y),
            value_str,
            font=font_main,
            fill=C.DARK_GREY,
            anchor="ra",
        )

    footer_text = f"由 AstrBot SignIn 插件生成 | 共 {len(ranking_data)} 条记录"
    if len(ranking_data) > max_entries:
        footer_text += f"，显示前 {max_entries} 条"
    draw.text(
        (W / 2, H - 35),
        footer_text,
        font=font_footer,
        fill=C.GREY,
        anchor="mm",
    )
    with io.BytesIO() as img_byte_arr:
        img.save(img_byte_arr, format="JPEG", quality=95)
        return img_byte_arr.getvalue()
