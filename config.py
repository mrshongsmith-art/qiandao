"""
签到插件的配置和常量
"""

from pathlib import Path

# =====================================================================================
# --- 配置区和常量区 ---
# =====================================================================================
# 背景图源优先级: "local" 或 "api"
# "local": 优先使用本地图片，失败则尝试API
# "api": 优先使用API，失败则尝试本地图片
BG_SOURCE_PRIORITY = "api"

# 备用背景图API列表，将依次尝试
BG_API_URLS = [
    "https://www.dmoe.cc/random.php",
    "https://t.alcy.cc/ycy",
    "https://api.iw233.cn/api.php?sort=random",
]
AVATAR_API_URL_TEMPLATE = "https://q.qlogo.cn/g?b=qq&nk={user_id}&s=140"
HTTP_TIMEOUT = 20.0
TMP_IMAGE_RETENTION_DAYS = 7

# 本地图片目录列表
LOCAL_BG_DIRS = [
    Path(__file__).resolve().parent / "backgrounds",
    Path(__file__).resolve().parent / "tmp",
]


class ImageConstants:
    WHITE, BLACK, DARK_GREY, GREY, LIGHT_GREY, PALE_GREY = (
        "#FFFFFF",
        "#000000",
        "#333333",
        "#555555",
        "#E6E6E6",
        "#F0F0F0",
    )
    (
        CARD_WIDTH,
        CARD_AVATAR_SIZE,
        CARD_MAIN_FONT_SIZE,
        CARD_SUB_FONT_SIZE,
        CARD_TIPS_FONT_SIZE,
        CARD_MARGIN_M,
        CARD_MARGIN_S,
    ) = 800, 150, 36, 21, 18, 50, 30
    (
        MONTH_CAL_WIDTH,
        MONTH_CAL_HEIGHT,
        MONTH_CAL_SIGNED_COLOR,
        MONTH_CAL_TODAY_BORDER_COLOR,
    ) = 800, 600, "#4CAF50", "#2196F3"
    (
        YEAR_CAL_WIDTH,
        YEAR_CAL_HEIGHT,
        YEAR_CAL_SIGNED_COLOR,
        YEAR_CAL_TODAY_BORDER_COLOR,
    ) = 1200, 900, "#34A853", "#4285F4"
    (
        HELP_WIDTH,
        HELP_HEIGHT,
        HELP_BG_START,
        HELP_BG_END,
        HELP_TITLE_COLOR,
        HELP_CMD_COLOR,
        HELP_DESC_COLOR,
        HELP_EX_COLOR,
        HELP_BOX_COLOR,
    ) = (
        1000,
        1200,
        (28, 28, 48),
        (58, 38, 88),
        "#FFFFFF",
        "#82E0AA",
        "#D5DBDB",
        "#AAB7B8",
        (255, 255, 255, 25),
    )
