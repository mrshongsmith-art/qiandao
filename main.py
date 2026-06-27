"""
一个功能全面的 AstrBot 签到插件。
"""

import asyncio
import calendar
import random
import re
import time
from collections.abc import AsyncGenerator
from datetime import date, datetime, timedelta
from typing import TypedDict

import aiosqlite
import httpx

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, MessageEventResult, filter
from astrbot.api.star import Context, Star, register

from .config import (
    AVATAR_API_URL_TEMPLATE,
    BG_API_URLS,
    BG_SOURCE_PRIORITY,
    HTTP_TIMEOUT,
    LOCAL_BG_DIRS,
    TMP_IMAGE_RETENTION_DAYS,
)
from .image_utils import (
    create_fallback_bg,
    generate_calendar_image_sync,
    generate_card_image_sync,
    generate_help_image_sync,
    generate_ranking_image_sync,
    generate_year_calendar_image_sync,
)


class UserData(TypedDict):
    """用户数据类型提示"""

    user_id: str
    last_signin_time: int
    total_days: int
    total_count: int
    continuous_days: int
    is_today_signed: int
    resonance: float
    first_signin_time: int
    nickname: str


def get_day_start_timestamp(dt: date | None = None) -> int:
    """获取指定日期或当天的零点时间戳"""
    if dt is None:
        dt = date.today()
    return int(datetime.combine(dt, datetime.min.time()).timestamp())


@register(
    "signin自用签到",
    "樱小路真寻",
    "一个独立的日常签到插件，具有自适应布局和日历视图功能。",
    "1.0",  # Code cleanup and removal of migration logic
    "",
)
class SignInPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        self.db_path = LOCAL_BG_DIRS[0].parent / "signin.db"
        self.font_path = "C:/Windows/Fonts/msyh.ttc"

        # Ensure all local directories exist
        for folder in LOCAL_BG_DIRS:
            folder.mkdir(exist_ok=True)

        self.tmp_dir = LOCAL_BG_DIRS[1]  # Assuming tmp is the second one
        self._last_tmp_cleanup = 0.0

        self.http_client = httpx.AsyncClient(
            timeout=HTTP_TIMEOUT, follow_redirects=True
        )

        self._cleanup_tmp_images(force=True)
        asyncio.create_task(self._init_db())

    # --- Database Methods (Async) ---
    async def _init_db(self):
        """初始化数据库，创建必要的表和字段。"""
        try:
            async with aiosqlite.connect(self.db_path) as db:
                # 用户主表
                await db.execute(
                    "CREATE TABLE IF NOT EXISTS signin_users (user_id TEXT PRIMARY KEY, last_signin_time INTEGER DEFAULT 0, total_days INTEGER DEFAULT 0, total_count INTEGER DEFAULT 0, continuous_days INTEGER DEFAULT 0, is_today_signed INTEGER DEFAULT 0, resonance REAL DEFAULT 0, first_signin_time INTEGER DEFAULT 0, nickname TEXT)"
                )
                # 签到历史表，使用INTEGER时间戳存储日期
                await db.execute(
                    "CREATE TABLE IF NOT EXISTS signin_history (user_id TEXT, signin_date INTEGER, PRIMARY KEY (user_id, signin_date))"
                )

                # 兼容旧版本的字段调整（执行一次后会自动忽略）
                try:
                    await db.execute(
                        "ALTER TABLE signin_users RENAME COLUMN rough TO resonance"
                    )
                except aiosqlite.OperationalError:
                    pass
                try:
                    await db.execute(
                        "ALTER TABLE signin_users ADD COLUMN nickname TEXT"
                    )
                except aiosqlite.OperationalError:
                    pass

                await db.commit()
            logger.info("Database initialized successfully.")
        except aiosqlite.Error as e:
            logger.error(f"Database initialization failed: {e}")

    async def _get_signin_dates(
        self, user_id: str, year: int, month: int | None = None
    ) -> set[str]:
        """根据年份和可选的月份，从数据库获取用户的签到日期集合。"""
        try:
            async with aiosqlite.connect(self.db_path) as db:
                if month:
                    start_dt = datetime(year, month, 1)
                    end_dt = datetime(
                        year, month, calendar.monthrange(year, month)[1], 23, 59, 59
                    )
                else:
                    start_dt = datetime(year, 1, 1)
                    end_dt = datetime(year, 12, 31, 23, 59, 59)

                start_ts = int(start_dt.timestamp())
                end_ts = int(end_dt.timestamp())

                query = "SELECT signin_date FROM signin_history WHERE user_id = ? AND signin_date BETWEEN ? AND ?"
                params = (user_id, start_ts, end_ts)

                async with db.execute(query, params) as cursor:
                    # 将时间戳转换回 "YYYY-MM-DD" 字符串以供图像生成函数使用
                    return {
                        date.fromtimestamp(row[0]).strftime("%Y-%m-%d")
                        for row in await cursor.fetchall()
                    }
        except aiosqlite.Error as e:
            logger.error(f"Failed to get sign-in dates for user {user_id}: {e}")
            return set()

    # --- Command Handlers & Helpers ---
    def _get_args_from_event(self, event: AstrMessageEvent, command: str) -> str:
        message, command_with_slash = (event.message_str.strip(), f"/{command}")
        if message.startswith(command_with_slash):
            return message[len(command_with_slash) :].strip()
        if message.startswith(command):
            return message[len(command) :].strip()
        return ""

    def _cleanup_tmp_images(self, force: bool = False):
        now = time.time()
        if not force and now - self._last_tmp_cleanup < 3600:
            return

        self._last_tmp_cleanup = now
        cutoff = now - TMP_IMAGE_RETENTION_DAYS * 24 * 60 * 60
        deleted_count = 0
        for pattern in ("*.jpg", "*.jpeg", "*.png", "*.webp"):
            for image_path in self.tmp_dir.glob(pattern):
                try:
                    if image_path.is_file() and image_path.stat().st_mtime < cutoff:
                        image_path.unlink()
                        deleted_count += 1
                except OSError as e:
                    logger.warning(f"Failed to clean tmp image {image_path}: {e}")

        if deleted_count:
            logger.info(
                f"Cleaned {deleted_count} tmp images older than "
                f"{TMP_IMAGE_RETENTION_DAYS} days."
            )

    async def _send_image_response(
        self, event: AstrMessageEvent, image_bytes: bytes, prefix: str
    ):
        self._cleanup_tmp_images()
        tmp_path = (
            self.tmp_dir / f"{prefix}_{event.get_sender_id()}_{int(time.time())}.jpg"
        )
        try:
            tmp_path.write_bytes(image_bytes)
            yield event.image_result(str(tmp_path)).stop_event()
        except Exception as e:
            logger.error(f"Failed to send '{prefix}' image: {e}")
            yield event.plain_result(f"生成 {prefix} 图像失败。").stop_event()

    def _get_resonance(self) -> float:
        return random.randint(2, 10) / 10.0

    async def _get_signin_card_assets(self, user_id: str) -> tuple[bytes, bytes | None]:
        bg_image_bytes, avatar_image_bytes = None, None

        async def get_local_bg():
            image_suffixes = {".jpg", ".jpeg", ".png", ".webp"}
            local_bg_dir = LOCAL_BG_DIRS[0]
            all_local_images = [
                image_path
                for image_path in local_bg_dir.iterdir()
                if image_path.is_file() and image_path.suffix.lower() in image_suffixes
            ]

            if all_local_images:
                try:
                    return random.choice(all_local_images).read_bytes()
                except Exception as e:
                    logger.error(f"Failed to read local background image: {e}")
            return None

        async def get_api_bg():
            async with httpx.AsyncClient(
                timeout=HTTP_TIMEOUT, follow_redirects=True
            ) as client:
                for api_url in BG_API_URLS:
                    try:
                        res = await client.get(api_url)
                        if res.status_code == 200:
                            logger.info(
                                f"Successfully fetched background from {api_url}"
                            )
                            # 保存到tmp目录
                            img_bytes = res.content
                            filename = (
                                f"{int(time.time())}_{random.randint(1000, 9999)}.jpg"
                            )
                            with open(self.tmp_dir / filename, "wb") as f:
                                f.write(img_bytes)
                            return img_bytes
                        logger.warning(
                            f"Background API {api_url} returned "
                            f"status {res.status_code}."
                        )
                    except (httpx.HTTPStatusError, httpx.RequestError) as e:
                        logger.warning(
                            f"Failed to fetch background from {api_url}: {e}"
                        )
                        continue
            return None

        if BG_SOURCE_PRIORITY == "local":
            bg_image_bytes = await get_local_bg()
            if not bg_image_bytes:
                bg_image_bytes = await get_api_bg()
        else:  # api priority
            bg_image_bytes = await get_api_bg()
            if not bg_image_bytes:
                bg_image_bytes = await get_local_bg()

        # 获取头像
        try:
            async with httpx.AsyncClient(
                timeout=HTTP_TIMEOUT, follow_redirects=True
            ) as client:
                avatar_res = await client.get(
                    AVATAR_API_URL_TEMPLATE.format(user_id=user_id)
                )
                avatar_res.raise_for_status()
                avatar_image_bytes = avatar_res.content
        except (httpx.HTTPStatusError, httpx.RequestError) as e:
            logger.warning(f"Failed to fetch avatar for {user_id}: {e}")

        # 如果所有方法都失败，则创建默认背景
        if not bg_image_bytes:
            logger.info("All background sources failed, creating default fallback.")
            bg_image_bytes = create_fallback_bg()

        return bg_image_bytes, avatar_image_bytes

    @filter.command("签到", alias={"打卡", "报到"})
    async def sign_in(
        self, event: AstrMessageEvent
    ) -> AsyncGenerator[MessageEventResult, None]:
        try:
            # 增加随机延迟，缓解并发请求时的发送压力
            await asyncio.sleep(random.uniform(0.5, 1.5))

            setattr(event, "_signin_processed", True)
            user_id, user_name, now_ts, today_date = (
                str(event.get_sender_id()),
                event.get_sender_name(),
                int(time.time()),
                date.today(),
            )
            today_start_ts = get_day_start_timestamp(today_date)
            user_data: UserData | None = None
            user_tips, add_resonance, display_timestamp = "", 0.0, now_ts

            async with aiosqlite.connect(self.db_path) as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute(
                    "SELECT * FROM signin_users WHERE user_id = ?", (user_id,)
                )
                user_data_row = await cursor.fetchone()

                if not user_data_row:
                    user_tips, add_resonance = "首次签到成功！", self._get_resonance()
                    user_data = UserData(
                        user_id=user_id,
                        last_signin_time=now_ts,
                        total_days=1,
                        total_count=1,
                        continuous_days=1,
                        is_today_signed=1,
                        resonance=add_resonance,
                        first_signin_time=now_ts,
                        nickname=user_name,
                    )
                    await db.execute(
                        "INSERT OR IGNORE INTO signin_history (user_id, signin_date) VALUES (?, ?)",
                        (user_id, today_start_ts),
                    )
                    cols, placeholders = (
                        ", ".join(user_data.keys()),
                        ", ".join("?" * len(user_data)),
                    )
                    await db.execute(
                        f"REPLACE INTO signin_users ({cols}) VALUES ({placeholders})",
                        tuple(user_data.values()),
                    )
                else:
                    user_data = UserData(**dict(user_data_row))
                    last_signin_date = date.fromtimestamp(user_data["last_signin_time"])

                    if last_signin_date == today_date:
                        user_tips, display_timestamp = (
                            "今日已重复签到！",
                            user_data["last_signin_time"],
                        )
                        user_data["total_count"] += 1
                        await db.execute(
                            "UPDATE signin_users SET total_count = ?, nickname = ? WHERE user_id = ?",
                            (user_data["total_count"], user_name, user_id),
                        )
                    else:
                        await db.execute(
                            "INSERT OR IGNORE INTO signin_history (user_id, signin_date) VALUES (?, ?)",
                            (user_id, today_start_ts),
                        )
                        count_cursor = await db.execute(
                            "SELECT COUNT(*) FROM signin_history WHERE user_id = ?",
                            (user_id,),
                        )
                        row = await count_cursor.fetchone()
                        correct_total_days = row[0] if row else 0

                        is_continuous = (today_date - last_signin_date).days == 1
                        continuous_days = (
                            user_data["continuous_days"] + 1 if is_continuous else 1
                        )

                        if is_continuous:
                            user_tips = f"连续签到 {continuous_days} 天！"
                        else:
                            user_tips = "签到成功！可惜断签了呢~"

                        add_resonance = self._get_resonance()
                        new_resonance = user_data.get("resonance", 0.0) + add_resonance

                        user_data.update(
                            last_signin_time=now_ts,
                            total_days=correct_total_days,
                            total_count=user_data["total_count"] + 1,
                            continuous_days=continuous_days,
                            is_today_signed=1,
                            resonance=new_resonance,
                            nickname=user_name,
                        )
                        await db.execute(
                            "UPDATE signin_users SET last_signin_time=?, total_days=?, total_count=?, continuous_days=?, is_today_signed=1, resonance=?, nickname=? WHERE user_id=?",
                            (
                                user_data["last_signin_time"],
                                user_data["total_days"],
                                user_data["total_count"],
                                user_data["continuous_days"],
                                user_data["resonance"],
                                user_data["nickname"],
                                user_id,
                            ),
                        )
                await db.commit()

            final_user_data = user_data or {}
            img_data = {
                "user_id": user_id,
                "nickname": user_name,
                "user_tips": user_tips,
                "CardDay": final_user_data.get("total_days", 1),
                "CardContinuous": final_user_data.get("continuous_days", 1),
                "CardResonance": final_user_data.get("resonance", 0.0),
                "addResonance": add_resonance,
                "display_time": display_timestamp,
            }
            bg_bytes, avatar_bytes = await self._get_signin_card_assets(user_id)
            if bg_bytes is None:
                # This should not happen due to the fallback in _get_signin_card_assets
                logger.error("Background image is None even after fallback.")
                bg_bytes = create_fallback_bg()

            image_bytes = await asyncio.to_thread(
                generate_card_image_sync,
                img_data,
                bg_bytes,
                avatar_bytes,
                self.font_path,
            )
            async for result in self._send_image_response(event, image_bytes, "signin"):
                yield result
        except Exception as e:
            logger.error(f"An unexpected error occurred in sign_in: {e}", exc_info=True)
            yield event.plain_result(
                "处理签到时遇到未知错误，请联系管理员。"
            ).stop_event()

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def signin_keyword_handler(self, event: AstrMessageEvent):
        try:
            if getattr(event, "_signin_processed", False):
                return
            if event.message_str.strip() in {"打卡", "签到"}:
                logger.info(f"签到关键词处理器被触发: '{event.message_str.strip()}'")
                async for result in self.sign_in(event):
                    yield result
        except Exception as e:
            logger.error(
                f"An unexpected error occurred in signin_keyword_handler: {e}",
                exc_info=True,
            )

    @filter.command("签到查询", alias={"查询签到"})
    async def query_signin(self, event: AstrMessageEvent):
        try:
            usage_text = "请提供正确的查询参数！\n用法:\n- /查询签到 2024\n- /查询签到 2024-05\n- /查询签到 2024-05-06\n可以追加 QQ号 查询他人记录，例如:\n/查询签到 2024-10 123456789"
            full_arg_str = self._get_args_from_event(
                event, "查询签到"
            ) or self._get_args_from_event(event, "签到查询")

            # 优化：使用正则表达式解析参数
            match = re.match(r"^\s*([\d\-]+)?\s*(\d+)?\s*$", full_arg_str)
            if not match:
                yield event.plain_result(usage_text).stop_event()
                return

            date_arg_str, user_id_arg = match.groups()

            # 如果只提供了数字，则假定为年份
            if not date_arg_str and user_id_arg and len(user_id_arg) == 4:
                date_arg_str = user_id_arg
                user_id_arg = None

            if not date_arg_str:
                yield event.plain_result(usage_text).stop_event()
                return

            target_user_id = user_id_arg or str(event.get_sender_id())

            async with aiosqlite.connect(self.db_path) as db:
                cursor = await db.execute(
                    "SELECT nickname FROM signin_users WHERE user_id = ?",
                    (target_user_id,),
                )
                row = await cursor.fetchone()
                if not row:
                    yield event.plain_result(
                        f"查询失败：用户 {target_user_id} 从未签到过。"
                    ).stop_event()
                    return
                target_user_name = row[0] or target_user_id

            # 尝试按 YYYY-MM-DD 格式解析
            try:
                target_date = datetime.strptime(date_arg_str, "%Y-%m-%d").date()
                target_ts = get_day_start_timestamp(target_date)
                async with aiosqlite.connect(self.db_path) as db:
                    cursor = await db.execute(
                        "SELECT 1 FROM signin_history WHERE user_id = ? AND signin_date = ?",
                        (target_user_id, target_ts),
                    )
                    result = await cursor.fetchone()
                user_display = (
                    "您"
                    if target_user_id == str(event.get_sender_id())
                    else f"用户 {target_user_name}"
                )
                yield event.plain_result(
                    f"查询成功！\n{user_display}在 {target_date.isoformat()} {'已经签到过了' if result else '没有签到记录哦~'}"
                ).stop_event()
                return
            except ValueError:
                pass

            # 尝试按 YYYY-MM 格式解析
            try:
                dt = datetime.strptime(date_arg_str, "%Y-%m")
                year, month = dt.year, dt.month
                signed_dates = await self._get_signin_dates(target_user_id, year, month)
                image_bytes = await asyncio.to_thread(
                    generate_calendar_image_sync,
                    target_user_name,
                    target_user_id,
                    year,
                    month,
                    signed_dates,
                    self.font_path,
                )
                async for result in self._send_image_response(
                    event, image_bytes, "month"
                ):
                    yield result
                return
            except ValueError:
                pass

            # 尝试按 YYYY 格式解析
            try:
                year = int(date_arg_str)
                datetime(year=year, month=1, day=1)  # 验证年份有效性
                signed_dates = await self._get_signin_dates(target_user_id, year)
                image_bytes = await asyncio.to_thread(
                    generate_year_calendar_image_sync,
                    target_user_name,
                    target_user_id,
                    year,
                    signed_dates,
                    self.font_path,
                )
                async for result in self._send_image_response(
                    event, image_bytes, "year"
                ):
                    yield result
                return
            except (ValueError, IndexError):
                pass

            yield event.plain_result(usage_text).stop_event()
        except Exception as e:
            logger.error(
                f"An unexpected error occurred in query_signin: {e}", exc_info=True
            )
            yield event.plain_result("查询时遇到未知错误，请联系管理员。").stop_event()

    @filter.command("签到排行", alias={"签到排名"})
    async def signin_ranking(self, event: AstrMessageEvent):
        try:
            arg_str = self._get_args_from_event(
                event, "签到排行"
            ) or self._get_args_from_event(event, "签到排名")

            # 总排行
            if not arg_str:
                try:
                    async with aiosqlite.connect(self.db_path) as db:
                        query = "SELECT u.nickname, h.user_id, COUNT(h.user_id) as c FROM signin_history h JOIN signin_users u ON h.user_id = u.user_id GROUP BY h.user_id ORDER BY c DESC"
                        results = await (await db.execute(query)).fetchall()
                    if not results:
                        yield event.plain_result("还没有任何人签到过哦~").stop_event()
                        return
                    data = [(f"{(n or uid)} ({uid})", c) for n, uid, c in results]
                    title = "签到总排行榜"
                    image_bytes = await asyncio.to_thread(
                        generate_ranking_image_sync,
                        title,
                        data,
                        "count",
                        self.font_path,
                    )
                    async for result in self._send_image_response(
                        event, image_bytes, "rank_total"
                    ):
                        yield result
                    return
                except aiosqlite.Error as e:
                    logger.error(f"Failed to generate total ranking: {e}")
                    yield event.plain_result("获取总排行图片失败。").stop_event()
                    return

            # 日排行: YYYY-MM-DD
            try:
                target_date_obj = datetime.strptime(arg_str, "%Y-%m-%d").date()
                target_date_str = target_date_obj.isoformat()
                async with aiosqlite.connect(self.db_path) as db:
                    if target_date_obj == date.today():
                        query = "SELECT u.nickname, u.user_id, u.last_signin_time FROM signin_users u WHERE u.is_today_signed = 1 AND u.last_signin_time >= ? ORDER BY u.last_signin_time ASC"
                        today_start_ts = get_day_start_timestamp()
                        results = await (
                            await db.execute(query, (today_start_ts,))
                        ).fetchall()
                        data = [
                            (
                                f"{(n or uid)} ({uid})",
                                datetime.fromtimestamp(ts).strftime("%H:%M:%S"),
                            )
                            for n, uid, ts in results
                        ]
                        title = f"{target_date_str} 签到报告"
                        image_bytes = await asyncio.to_thread(
                            generate_ranking_image_sync,
                            title,
                            data,
                            "time",
                            self.font_path,
                        )
                        async for result in self._send_image_response(
                            event, image_bytes, "rank_day"
                        ):
                            yield result
                    else:  # 历史日排行
                        day_start_ts = get_day_start_timestamp(target_date_obj)
                        query = "SELECT u.nickname, u.user_id FROM signin_history h JOIN signin_users u ON h.user_id = u.user_id WHERE h.signin_date = ? ORDER BY u.rowid"
                        results = await (
                            await db.execute(query, (day_start_ts,))
                        ).fetchall()
                        data = [(f"{(n or uid)} ({uid})", "") for n, uid in results]
                        title = f"{target_date_str} 签到记录"
                        image_bytes = await asyncio.to_thread(
                            generate_ranking_image_sync,
                            title,
                            data,
                            "none",
                            self.font_path,
                        )
                        async for result in self._send_image_response(
                            event, image_bytes, "rank_day_hist"
                        ):
                            yield result
                return
            except ValueError:
                pass
            except aiosqlite.Error as e:
                logger.error(f"Failed to generate daily ranking for {arg_str}: {e}")
                yield event.plain_result("生成日排行图片失败。").stop_event()
                return

            # 月排行: YYYY-MM
            try:
                dt = datetime.strptime(arg_str, "%Y-%m")
                start_ts = int(dt.replace(day=1).timestamp())
                month_end_day = calendar.monthrange(dt.year, dt.month)[1]
                end_ts = int(
                    dt.replace(
                        day=month_end_day, hour=23, minute=59, second=59
                    ).timestamp()
                )
                async with aiosqlite.connect(self.db_path) as db:
                    query = "SELECT u.nickname, h.user_id, COUNT(h.user_id) as c FROM signin_history h JOIN signin_users u ON h.user_id = u.user_id WHERE h.signin_date BETWEEN ? AND ? GROUP BY h.user_id ORDER BY c DESC"
                    results = await (
                        await db.execute(query, (start_ts, end_ts))
                    ).fetchall()
                if not results:
                    yield event.plain_result(
                        f"{dt.year}年{dt.month}月还没有人签到哦~"
                    ).stop_event()
                    return
                data = [(f"{(n or uid)} ({uid})", c) for n, uid, c in results]
                title = f"{dt.year}年{dt.month}月 签到排行榜"
                image_bytes = await asyncio.to_thread(
                    generate_ranking_image_sync, title, data, "count", self.font_path
                )
                async for result in self._send_image_response(
                    event, image_bytes, "rank_month"
                ):
                    yield result
                return
            except ValueError:
                pass
            except aiosqlite.Error as e:
                logger.error(f"Failed to generate month ranking for {arg_str}: {e}")
                yield event.plain_result("获取本月排行图片失败。").stop_event()
                return

            # 年排行: YYYY
            try:
                year = int(arg_str)
                start_ts = int(datetime(year, 1, 1).timestamp())
                end_ts = int(datetime(year, 12, 31, 23, 59, 59).timestamp())
                async with aiosqlite.connect(self.db_path) as db:
                    query = "SELECT u.nickname, h.user_id, COUNT(h.user_id) as c FROM signin_history h JOIN signin_users u ON h.user_id = u.user_id WHERE h.signin_date BETWEEN ? AND ? GROUP BY h.user_id ORDER BY c DESC"
                    results = await (
                        await db.execute(query, (start_ts, end_ts))
                    ).fetchall()
                if not results:
                    yield event.plain_result(f"{year}年还没有人签到哦~").stop_event()
                    return
                data = [(f"{(n or uid)} ({uid})", c) for n, uid, c in results]
                title = f"{year}年 签到排行榜"
                image_bytes = await asyncio.to_thread(
                    generate_ranking_image_sync, title, data, "count", self.font_path
                )
                async for result in self._send_image_response(
                    event, image_bytes, "rank_year"
                ):
                    yield result
                return
            except (ValueError, IndexError):
                pass
            except aiosqlite.Error as e:
                logger.error(f"Failed to generate year ranking for {arg_str}: {e}")
                yield event.plain_result("获取本年排行图片失败。").stop_event()
                return

            yield event.plain_result(
                f"无法识别的格式 “{arg_str}”。\n请使用 YYYY, YYYY-MM, 或 YYYY-MM-DD。"
            ).stop_event()
        except Exception as e:
            logger.error(
                f"An unexpected error occurred in signin_ranking: {e}", exc_info=True
            )
            yield event.plain_result(
                "生成排行榜时遇到未知错误，请联系管理员。"
            ).stop_event()

    @filter.command("签到帮助", alias={"signin_help"})
    async def show_help(
        self, event: AstrMessageEvent
    ) -> AsyncGenerator[MessageEventResult, None]:
        try:
            image_bytes = await asyncio.to_thread(
                generate_help_image_sync, self.font_path
            )
            async for result in self._send_image_response(event, image_bytes, "help"):
                yield result
        except Exception as e:
            logger.error(
                f"An unexpected error occurred in show_help: {e}", exc_info=True
            )
            yield event.plain_result(
                "生成帮助图片时遇到未知错误，请联系管理员。"
            ).stop_event()

    @filter.command("首次签到")
    async def first_sign_in_time(
        self, event: AstrMessageEvent
    ) -> AsyncGenerator[MessageEventResult, None]:
        try:
            async with aiosqlite.connect(self.db_path) as db:
                cursor = await db.execute(
                    "SELECT first_signin_time FROM signin_users WHERE user_id = ?",
                    (str(event.get_sender_id()),),
                )
                row = await cursor.fetchone()
            if not row or not row[0]:
                yield event.plain_result("你还没有签到过哦~").stop_event()
                return
            time_str = datetime.fromtimestamp(row[0]).strftime("%Y-%m-%d %H:%M:%S")
            yield event.plain_result(f"您首次签到时间: {time_str}").stop_event()
        except Exception as e:
            logger.error(
                f"An unexpected error occurred in first_sign_in_time: {e}",
                exc_info=True,
            )
            yield event.plain_result("查询首次签到时间时遇到未知错误。").stop_event()

    @filter.command("校准签到数据")
    async def calibrate_signin_data(self, event: AstrMessageEvent):
        try:
            if self._get_args_from_event(event, "校准签到数据"):
                yield event.plain_result(
                    "提示：此命令用于校准所有用户，无需指定QQ号。"
                ).stop_event()
                return
            yield event.plain_result(
                "开始全局签到数据校准... 这可能需要一些时间，请耐心等待。"
            ).stop_event()
            logger.info(
                f"Global sign-in data calibration triggered by {event.get_sender_id()}."
            )
            updated_count = 0
            async with aiosqlite.connect(self.db_path) as db:
                cursor = await db.execute("SELECT DISTINCT user_id FROM signin_history")
                all_user_ids = [row[0] for row in await cursor.fetchall()]
                processed_count = len(all_user_ids)
                for user_id in all_user_ids:
                    user_cursor = await db.execute(
                        "SELECT total_days, continuous_days FROM signin_users WHERE user_id = ?",
                        (user_id,),
                    )
                    old_data_row = await user_cursor.fetchone()
                    history_cursor = await db.execute(
                        "SELECT signin_date FROM signin_history WHERE user_id = ? ORDER BY signin_date ASC",
                        (user_id,),
                    )
                    # 将时间戳转换为date对象进行计算
                    unique_dates = [
                        date.fromtimestamp(row[0])
                        for row in await history_cursor.fetchall()
                    ]

                    new_total_days = len(unique_dates)
                    new_continuous_days = 0
                    if unique_dates and (date.today() - unique_dates[-1]).days <= 1:
                        new_continuous_days = 1
                        for i in range(len(unique_dates) - 1, 0, -1):
                            if unique_dates[i] - unique_dates[i - 1] == timedelta(
                                days=1
                            ):
                                new_continuous_days += 1
                            else:
                                break
                    old_total = old_data_row[0] if old_data_row else -1
                    old_continuous = old_data_row[1] if old_data_row else -1
                    if (
                        new_total_days != old_total
                        or new_continuous_days != old_continuous
                    ):
                        updated_count += 1
                        await db.execute(
                            "UPDATE signin_users SET total_days = ?, continuous_days = ? WHERE user_id = ?",
                            (new_total_days, new_continuous_days, user_id),
                        )
                await db.commit()
            summary = f"✅ 全局数据校准完成！\n总共检查了 {processed_count} 名用户。\n修正了 {updated_count} 名数据不一致的用户。"
            logger.info(
                f"Global calibration finished. Processed: {processed_count}, Updated: {updated_count}"
            )
            yield event.plain_result(summary).stop_event()
        except aiosqlite.Error as e:
            logger.error(f"全局校准时发生数据库错误: {e}", exc_info=True)
            yield event.plain_result(f"校准失败，数据库操作出错: {e}").stop_event()
        except Exception as e:
            logger.error(
                f"An unexpected error occurred in calibrate_signin_data: {e}",
                exc_info=True,
            )
            yield event.plain_result("校准失败，发生未知错误。").stop_event()

    async def terminate(self):
        # 优化：安全关闭 http_client
        await self.http_client.aclose()
        logger.info("Sign-in plugin terminated and HTTP client closed.")
