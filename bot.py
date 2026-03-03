############################################################
# Ai_Growth_bot v1.260209.1 — Помощник для маркетолога (aiogram 3.x, Python 3.8+)
# — 4 модели для текстовых задач: MiniMAx M2.1, Llama 3.3 70B, GPT-OSS 120B, DeepSeek V3.2
# — Health Check: /statusmodel проверяет модели реальными запросами
# — КРЕАТИВЫ: Генерация 5 идей → выбор → генерация текстов
#   • Идеи отправляются через MarkdownV2 (triple backticks работают нативно)
# — СТАТИСТИКА: Детальная статистика по типам запросов + логирование
#   • /account — реальная статистика used/limit (месячный период)
#   • /stats — глобальная статистика для админа (7 дней)
#   • /premium — описание тарифов с кнопками покупки
# — ЛИМИТЫ: Месячный период (Free: 10, Premium: 100, Premium X2: 200)
# — ОПЛАТА: Robokassa (боевой режим, реальные цены 390/690 ₽)
#   • Проверка лимита перед выполнением запроса
#   • При превышении — сообщение с предложением купить Premium
#   • /test_pay — тестовый платёж 1 рубль (для проверки webhook)
# — ПЛАТЕЖИ: Таблица payments для хранения успешных оплат
#   • Функции: log_payment(), activate_subscription(), update_subscription_extend()
#   • Поле subscription_end в mlab_users для отслеживания окончания подписки
############################################################

import logging
import asyncio
import html
import uuid
from datetime import datetime, timedelta

# === Клавиатуры Telegram ===
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton

# === Aiogram (Telegram Bot) ===
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, StateFilter
from aiogram.enums import ParseMode
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram import Router
from aiogram.client.default import DefaultBotProperties

# === Работа с SQLite ===
import sqlite3
from contextlib import closing
import aiosqlite

# === Утилиты ===
import re
from html import unescape
from bs4 import BeautifulSoup

# === Модуль AI-моделей ===
import models

# === Модуль оплаты ===
import payments


# ==========================================================
# 1. КОНФИГ И НАСТРОЙКИ
# ==========================================================
import os
from dotenv import load_dotenv
load_dotenv()

def _get_str(env_key: str, default: str) -> str:
    """Безопасно читает строку из окружения: trim + фолбек, если пусто."""
    val = os.getenv(env_key, "")
    val = val.strip() if isinstance(val, str) else ""
    return val or default

def _get_int(env_key: str, default: int) -> int:
    """Безопасно читает int из окружения: пусто/ошибка -> фолбек."""
    val = os.getenv(env_key, None)
    try:
        return int(str(val).strip()) if val not in (None, "") else default
    except Exception:
        return default

# --- Основные параметры ---
TOKEN          = os.getenv("TG_BOT_TOKEN")
BOT_ID         = _get_int("BOT_ID", 7)
DB_PATH        = os.getenv("DB_PATH", "./data/chat_history.db")
DB_PATH_STATS  = os.getenv("DB_PATH_STATS", "./data/ai_growth_bot.db")
PROMPTS_DIR    = os.getenv("PROMPTS_DIR", "./prompts")
NOTIFY_CHAT_ID = _get_int("NOTIFY_CHAT_ID", -1002802983497)
ADMIN_IDS      = _get_str("ADMIN_IDS", "")

# --- Настройки логирования ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)


# ==========================================================
# 2. КОНФИГ И НАСТРОЙКИ
# ==========================================================


# ==========================================================
# 3. НИЖНЯЯ КНОПКА «МЕНЮ» (ReplyKeyboard)
# ==========================================================
REPLY_MENU_TEXT = "☰ Меню"

def build_reply_menu_kb() -> ReplyKeyboardMarkup:
    """Постоянная кнопка «Меню» рядом с полем ввода."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=REPLY_MENU_TEXT)]],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Сообщение..."
    )


# ==========================================================
# 3. SANITIZE HTML ПОД TELEGRAM
# ==========================================================
_ALLOWED_TAGS = {"b", "strong", "i", "em", "u", "s", "a", "code", "pre", "blockquote"}

def _strip_unsupported_tags(html: str) -> str:
    """Удаляет неподдерживаемые HTML-теги, оставляет только разрешённые."""
    if not html:
        return ""
    txt = html

    # Замена <br> на перевод строки
    txt = re.sub(r'(?is)<br\s*/?>', '\n', txt)

    # Убираем обёртки
    txt = re.sub(r'(?is)<!doctype.*?>', '', txt)
    txt = re.sub(r'(?is)</?(html|head|body|meta|title|style|script)[^>]*>', '', txt)

    # Замена параграфов/блоков на переносы
    txt = re.sub(r'(?is)</?p[^>]*>', '\n', txt)
    txt = re.sub(r'(?is)</?(div|section|article|header|footer|h[1-6])[^>]*>', '\n', txt)

    # Списки
    txt = re.sub(r'(?is)</?(ul|ol)[^>]*>', '\n', txt)
    txt = re.sub(r'(?is)</li[^>]*>', '\n', txt)
    txt = re.sub(r'(?is)<li[^>]*>', '• ', txt)

    # Оставляем только разрешённые теги
    def _keep_or_strip(m):
        slash, tag, attrs = m.group(1), m.group(2).lower(), m.group(3) or ""
        if tag in _ALLOWED_TAGS:
            if tag == "a":
                href = re.search(r'href\s*=\s*"(.*?)"', attrs, flags=re.I)
                return f"<{slash}{tag}{' href=\"'+href.group(1)+'\"' if (href and not slash) else ''}>"
            return f"<{slash}{tag}>"
        return ""

    txt = re.sub(r'<(/?)([a-zA-Z0-9]+)([^>]*)>', _keep_or_strip, txt)

    # Чистка переносов
    txt = re.sub(r'\n{3,}', '\n\n', txt).strip()

    # Декодирование сущностей
    txt = unescape(txt)
    return txt

def sanitize_for_telegram(html: str) -> str:
    """Публичный метод очистки HTML для Telegram."""
    return _strip_unsupported_tags(html)

def fix_and_sanitize_html(html: str) -> str:
    """Исправляет сломанные HTML-теги с помощью BeautifulSoup и затем очищает результат."""
    if not html:
        return ""

    try:
        soup = BeautifulSoup(html, "html.parser")
        fixed_html = str(soup)
    except Exception as e:
        logger.warning(f"[fix_and_sanitize_html] Ошибка BeautifulSoup: {e}. Используем оригинальный HTML.")
        fixed_html = html

    return _strip_unsupported_tags(fixed_html)


# ==========================================================
# 4. FSM СОСТОЯНИЯ
# ==========================================================
class Form(StatesGroup):
    waiting_for_input = State()
    waiting_for_support_message = State()  # Состояние для обработки обращения в поддержку


# ==========================================================
# 5. ФУНКЦИИ ДЛЯ РАБОТЫ С БД
# ==========================================================
async def save_user(telegram_id, username, first_name, last_name, bot_id, project_name=None):
    """Сохраняет пользователя в таблицу users или обновляет данные."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO users (telegram_id, username, first_name, last_name, bot_id, project_name)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
                username=excluded.username,
                first_name=excluded.first_name,
                last_name=excluded.last_name,
                bot_id=excluded.bot_id,
                project_name=excluded.project_name
            """,
            (telegram_id, username, first_name, last_name, bot_id, project_name)
        )
        await db.commit()

async def save_message(
    owner_telegram_id, from_id, from_username, to_id, to_username,
    direction, text, bot_id, created_at=None
):
    """Сохраняет любое сообщение в БД."""
    if created_at is None:
        created_at = datetime.now().isoformat(sep=' ', timespec='seconds')
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO messages (
                owner_telegram_id, from_id, from_username, to_id, to_username,
                direction, text, bot_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (owner_telegram_id, from_id, from_username, to_id, to_username,
             direction, text, bot_id, created_at)
        )
        await db.commit()


# ==========================================================
# 6. ОТПРАВКА СООБЩЕНИЙ (HTML)
# ==========================================================
async def send_and_log(user_id, username, text=None, photo=None, reply_markup=None):
    """Отправляет сообщение пользователю (текст или фото) и логирует его как from_bot.

    Parameters:
    - text: HTML-текст сообщения (optional)
    - photo: FSInputFile или URL для отправки фото (optional)
    - reply_markup: inline keyboard (optional)
    """
    # Подготавливаем текст (если есть)
    text_sanitized = fix_and_sanitize_html(text) if text else ""

    if photo is not None:
        # Отправляем фото с подписью (если есть)
        # Note: aiogram Bot.send_photo does not support link_preview_options, remove it
        msg = await bot.send_photo(
            chat_id=user_id,
            photo=photo,
            caption=text_sanitized if text_sanitized else None,
            reply_markup=reply_markup,
            parse_mode=ParseMode.HTML
        )
        saved_text = text_sanitized or "[PHOTO]"
    else:
        # Отправляем обычное текстовое сообщение
        msg = await bot.send_message(
            chat_id=user_id,
            text=text_sanitized,
            reply_markup=reply_markup,
            parse_mode=ParseMode.HTML,
            link_preview_options=types.LinkPreviewOptions(is_disabled=True)
        )
        saved_text = text_sanitized

    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=BOT_ID,
        from_username=None,
        to_id=user_id,
        to_username=username,
        direction="from_bot",
        text=saved_text,
        bot_id=BOT_ID
    )
    return msg


# ==========================================================
# 7. ОТПРАВКА СООБЩЕНИЙ (MARKDOWNV2 — для идей)
# ==========================================================
async def send_ideas_markdown(user_id, username, text, reply_markup=None):
    """Отправляет сообщение с идеями через MarkdownV2 (triple backticks работают)."""
    await bot.send_message(
        chat_id=user_id,
        text=text,
        reply_markup=reply_markup,
        parse_mode=ParseMode.MARKDOWN_V2,
        link_preview_options=types.LinkPreviewOptions(is_disabled=True)
    )
    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=BOT_ID,
        from_username=None,
        to_id=user_id,
        to_username=username,
        direction="from_bot",
        text=text,
        bot_id=BOT_ID
    )


# ==========================================================
# 8. СТАТИСТИКА И ЛИМИТЫ (MLAB DB)
# ==========================================================
SUBSCRIPTION_LIMITS = {
    "free": 10,
    "premium": 100,
    "premium_x2": 200
}

# Цены для Premium тарифов
SUBSCRIPTION_PRICES = {
    "premium": "390 ₽/месяц",
    "premium_x2": "590 ₽/месяц"
}


async def check_limit(telegram_id: int) -> tuple:
    """
    Проверяет, не превышен ли лимит пользователя.
    
    Возвращает:
    - (True, None) если лимит не превышен или подписка активна
    - (False, message) если лимит превышен
    """
    user_stats = await get_user_stats(telegram_id)
    if not user_stats:
        await create_user_if_not_exists(telegram_id, None, None)
        user_stats = await get_user_stats(telegram_id)
    
    tier = user_stats.get("subscription_tier", "free")
    limit = SUBSCRIPTION_LIMITS.get(tier, 10)
    used = user_stats.get("requests_count", 0)
    subscription_end = user_stats.get("subscription_end")
    
    # Проверяем, активна ли подписка
    subscription_active = False
    if subscription_end:
        try:
            end_date = datetime.strptime(subscription_end, "%Y-%m-%d")
            if end_date > datetime.now():
                subscription_active = True
        except (ValueError, TypeError):
            pass
    
    # Если подписка активна — лимит не применяется
    if subscription_active:
        return True, None
    
    # Проверяем новый месяц (30 дней)
    month_start = user_stats.get("month_start", "")
    if month_start:
        try:
            month_start_date = datetime.strptime(month_start, "%Y-%m-%d")
            today = datetime.now()
            if (today - month_start_date).days >= 30:
                # Сбрасываем счётчик — лимит не превышен
                return True, None
        except (ValueError, TypeError):
            pass
    
    # Проверяем лимит
    if used >= limit:
        # Лимит превышен, подписка не активна
        if month_start:
            reset_date = (datetime.strptime(month_start, "%Y-%m-%d") + timedelta(days=30)).strftime("%d.%m.%Y")
        else:
            reset_date = "неизвестно"
        
        tier_name = "Free"
        if tier == "premium":
            tier_name = "Premium"
        elif tier == "premium_x2":
            tier_name = "Premium X2"
        
        message = (
            f"🚫 <b>Лимит исчерпан</b>\n\n"
            f"Вы использовали все <b>{limit}</b> запросов по тарифу <b>{tier_name}</b>.\n\n"
            f"Лимит обновится: <b>{reset_date}</b>\n\n"
            f"Хотите продолжить без ограничений?\n"
            f"Подключите Премиум → /premium"
        )
        return False, message
    
    return True, None

# Названия типов задач для отображения
TASK_TYPE_NAMES = {
    "audit_full": "🔍 Полный аудит сайта",
    "audit_positioning": "📊 Позиционирование на рынке",
    "funnel": "🎯 Воронки и стратегия",
    "creative": "✍️ Рекламные тексты",
    "image": "🖼️ Изображения",
    "video": "🎬 Видео"
}

# Карта task_type для логирования (упрощённые названия)
TASK_TYPE_MAP = {
    "audit": "audit",
    "audit_positioning": "audit_positioning",
    "funnel": "funnel",
    "creative": "creative",
    "image": "image",
    "video": "video"
}


async def init_stats_db():
    """Создаёт таблицы mlab_users, request_logs и payments если их нет."""
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        # Основная таблица пользователей (лимиты на месяц)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS mlab_users (
                telegram_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                subscription_tier TEXT DEFAULT 'free',
                requests_count INTEGER DEFAULT 0,
                month_start TEXT,
                created_at TEXT DEFAULT (datetime('now')),
                subscription_end TEXT
            )
        """)

        # Таблица логов запросов (детальная статистика по типам)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS request_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                task_type TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (telegram_id) REFERENCES mlab_users(telegram_id)
            )
        """)

        # Таблица платежей (успешные оплаты)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                amount INTEGER,
                tariff_type TEXT,
                paid_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (telegram_id) REFERENCES mlab_users(telegram_id)
            )
        """)

        await db.commit()
    logger.info("[STATS DB] Таблицы mlab_users, request_logs и payments готовы")


async def get_user_stats(telegram_id: int) -> dict:
    """Возвращает статистику пользователя или None если не найден."""
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM mlab_users WHERE telegram_id = ?",
            (telegram_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None


async def log_request(telegram_id: int, task_type: str):
    """
    Логирует запрос пользователя в request_logs и обновляет requests_count.
    Сброс лимитов происходит раз в месяц (30 дней).
    
    Параметры:
    - telegram_id: ID пользователя
    - task_type: тип задачи ('audit_full', 'audit_positioning', 'funnel', 'creative', 'image', 'video')
    """
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        db.row_factory = aiosqlite.Row
        
        # Получаем текущие данные пользователя
        async with db.execute(
            "SELECT requests_count, month_start FROM mlab_users WHERE telegram_id = ?",
            (telegram_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                requests_count = row["requests_count"]
                month_start = row["month_start"]
                
                # Проверяем новый месяц (30 дней)
                month_start_date = datetime.strptime(month_start, "%Y-%m-%d")
                today = datetime.now()
                if (today - month_start_date).days >= 30:
                    # Сбрасываем счётчик
                    await db.execute(
                        "UPDATE mlab_users SET requests_count = 0, month_start = ? WHERE telegram_id = ?",
                        (today.strftime("%Y-%m-%d"), telegram_id)
                    )
                    requests_count = 0
        
        # Логируем в request_logs
        await db.execute(
            "INSERT INTO request_logs (telegram_id, task_type) VALUES (?, ?)",
            (telegram_id, task_type)
        )
        
        # Инкрементируем requests_count
        await db.execute(
            "UPDATE mlab_users SET requests_count = requests_count + 1 WHERE telegram_id = ?",
            (telegram_id,)
        )
        
        await db.commit()


async def get_user_request_stats(telegram_id: int, days: int = 30) -> dict:
    """
    Возвращает статистику запросов пользователя по типам задач.
    
    Параметры:
    - telegram_id: ID пользователя
    - days: за какой период (по умолчанию 30 дней)
    
    Возвращает:
    - Словарь: {task_type: count}
    """
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        db.row_factory = aiosqlite.Row
        cutoff_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        
        async with db.execute("""
            SELECT task_type, COUNT(*) as count
            FROM request_logs
            WHERE telegram_id = ? AND created_at >= ?
            GROUP BY task_type
        """, (telegram_id, cutoff_date)) as cursor:
            rows = await cursor.fetchall()
            
    result = {}
    for row in rows:
        result[row["task_type"]] = row["count"]
    
    return result


async def get_global_stats(days: int = 7) -> dict:
    """
    Возвращает агрегированную статистику для админа.
    
    Параметры:
    - days: за какой период (по умолчанию 7 дней)
    
    Возвращает словарь с ключами:
    - total_users: общее количество пользователей
    - active_users: активных пользователей за период
    - total_requests: общее количество запросов
    - requests_by_type: {task_type: count}
    """
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        db.row_factory = aiosqlite.Row
        
        cutoff_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        
        # Общее количество пользователей
        async with db.execute("SELECT COUNT(*) as count FROM mlab_users") as cursor:
            total_users = (await cursor.fetchone())["count"]
        
        # Активные пользователи за период
        async with db.execute("""
            SELECT COUNT(DISTINCT telegram_id) as count
            FROM request_logs
            WHERE created_at >= ?
        """, (cutoff_date,)) as cursor:
            active_users = (await cursor.fetchone())["count"]
        
        # Общее количество запросов за период
        async with db.execute("""
            SELECT COUNT(*) as count FROM request_logs WHERE created_at >= ?
        """, (cutoff_date,)) as cursor:
            total_requests = (await cursor.fetchone())["count"]
        
        # Запросы по типам
        async with db.execute("""
            SELECT task_type, COUNT(*) as count
            FROM request_logs
            WHERE created_at >= ?
            GROUP BY task_type
            ORDER BY count DESC
        """, (cutoff_date,)) as cursor:
            rows = await cursor.fetchall()
        
    requests_by_type = {row["task_type"]: row["count"] for row in rows}
    
    return {
        "total_users": total_users,
        "active_users": active_users,
        "total_requests": total_requests,
        "requests_by_type": requests_by_type
    }


# === ФУНКЦИИ ДЛЯ РАБОТЫ С ПЛАТЕЖАМИ ===

async def log_payment(telegram_id: int, amount: int, tariff_type: str):
    """
    Записывает успешный платёж в таблицу payments.
    
    Параметры:
    - telegram_id: ID пользователя
    - amount: сумма платежа в рублях
    - tariff_type: 'premium' или 'premium_x2'
    """
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        await db.execute(
            "INSERT INTO payments (telegram_id, amount, tariff_type) VALUES (?, ?, ?)",
            (telegram_id, amount, tariff_type)
        )
        await db.commit()
    logger.info(f"[PAYMENT] Записан платёж: user={telegram_id}, amount={amount}, tariff={tariff_type}")


async def get_user_payments(telegram_id: int) -> list:
    """
    Возвращает историю платежей пользователя.
    
    Параметры:
    - telegram_id: ID пользователя
    
    Возвращает:
    - Список словарей с данными платежей
    """
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT amount, tariff_type, paid_at FROM payments WHERE telegram_id = ? ORDER BY id DESC",
            (telegram_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def activate_subscription(telegram_id: int, tariff_type: str, months: int = 1):
    """
    Активирует подписку пользователя после успешного платежа.
    
    Параметры:
    - telegram_id: ID пользователя
    - tariff_type: 'premium' или 'premium_x2'
    - months: количество месяцев подписки (по умолчанию 1)
    """
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        # Рассчитываем дату окончания подписки
        today = datetime.now()
        if months == 1:
            # Добавляем 1 месяц (или до следующего такого же числа)
            if today.month == 12:
                end_date = today.replace(year=today.year + 1, month=1)
            else:
                end_date = today.replace(month=today.month + 1)
        else:
            # Для нескольких месяцев
            total_months = today.month + months
            year_offset = (total_months - 1) // 12
            end_month = total_months % 12 if total_months % 12 != 0 else 12
            end_date = today.replace(year=today.year + year_offset, month=end_month)
        
        end_date_str = end_date.strftime("%Y-%m-%d")
        
        await db.execute("""
            UPDATE mlab_users 
            SET subscription_tier = ?, subscription_end = ?
            WHERE telegram_id = ?
        """, (tariff_type, end_date_str, telegram_id))
        
        await db.commit()
    
    logger.info(f"[SUBSCRIPTION] Активирована подписка: user={telegram_id}, tier={tariff_type}, end={end_date_str}")
    return end_date_str


async def update_subscription_extend(telegram_id: int, tariff_type: str, months: int = 1):
    """
    Расширяет существующую подписку пользователя.
    Если подписка ещё активна — добавляем к текущей дате окончания.
    Если подписка истекла — создаём новую.
    
    Параметры:
    - telegram_id: ID пользователя
    - tariff_type: 'premium' или 'premium_x2'
    - months: количество месяцев для добавления
    """
    user_stats = await get_user_stats(telegram_id)
    if not user_stats:
        # Создаём нового пользователя с подпиской
        month_start = datetime.now().strftime("%Y-%m-%d")
        
        # Рассчитываем дату окончания
        today = datetime.now()
        if today.month == 12:
            end_date = today.replace(year=today.year + 1, month=1)
        else:
            end_date = today.replace(month=today.month + 1)
        end_date_str = end_date.strftime("%Y-%m-%d")
        
        async with aiosqlite.connect(DB_PATH_STATS) as db:
            await db.execute("""
                INSERT INTO mlab_users (telegram_id, subscription_tier, subscription_end, month_start)
                VALUES (?, ?, ?, ?)
            """, (telegram_id, tariff_type, end_date_str, month_start))
            await db.commit()
        return end_date_str
    
    subscription_end = user_stats.get("subscription_end")
    current_tier = user_stats.get("subscription_tier", "free")
    
    # Определяем базовую дату для расширения
    if subscription_end:
        try:
            end_date = datetime.strptime(subscription_end, "%Y-%m-%d")
            # Если подписка ещё не истекла, расширяем от текущей даты
            if end_date > datetime.now():
                base_date = datetime.now()
            else:
                base_date = end_date
        except (ValueError, TypeError):
            base_date = datetime.now()
    else:
        base_date = datetime.now()
    
    # Рассчитываем новую дату окончания
    total_months = base_date.month + months
    year_offset = (total_months - 1) // 12
    end_month = total_months % 12 if total_months % 12 != 0 else 12
    new_end_date = base_date.replace(year=base_date.year + year_offset, month=end_month)
    new_end_date_str = new_end_date.strftime("%Y-%m-%d")
    
    # Обновляем подписку (всегда обновляем тариф на новый)
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        await db.execute("""
            UPDATE mlab_users 
            SET subscription_tier = ?, subscription_end = ?
            WHERE telegram_id = ?
        """, (tariff_type, new_end_date_str, telegram_id))
        await db.commit()
    
    logger.info(f"[SUBSCRIPTION] Расширена подписка: user={telegram_id}, tier={tariff_type}, new_end={new_end_date_str}")
    return new_end_date_str


async def create_user_if_not_exists(telegram_id: int, username: str = None, first_name: str = None):
    """Создаёт пользователя если его нет, возвращает True если создан."""
    user = await get_user_stats(telegram_id)
    if user:
        return False

    month_start = datetime.now().strftime("%Y-%m-%d")

    async with aiosqlite.connect(DB_PATH_STATS) as db:
        await db.execute("""
            INSERT INTO mlab_users (telegram_id, username, first_name, subscription_tier, requests_count, month_start)
            VALUES (?, ?, ?, 'free', 0, ?)
        """, (telegram_id, username, first_name, month_start))
        await db.commit()
    return True


async def check_and_increment_request(telegram_id: int, username: str = None, first_name: str = None) -> tuple:
    """Проверяет лимит и инкрементирует счётчик запросов."""
    user = await get_user_stats(telegram_id)
    if not user:
        await create_user_if_not_exists(telegram_id, username, first_name)
        user = await get_user_stats(telegram_id)

    # Проверяем новую неделю
    week_start = datetime.strptime(user["week_start"], "%Y-%m-%d")
    today = datetime.now()
    if (today - week_start).days >= 7:
        week_start = today.strftime("%Y-%m-%d")
        async with aiosqlite.connect(DB_PATH_STATS) as db:
            await db.execute(
                "UPDATE mlab_users SET requests_count = 0, week_start = ? WHERE telegram_id = ?",
                (week_start, telegram_id)
            )
            await db.commit()
        user["requests_count"] = 0
        user["week_start"] = week_start

    tier = user["subscription_tier"]
    limit = SUBSCRIPTION_LIMITS.get(tier, 10)
    used = user["requests_count"]
    remaining = limit - used

    if remaining > 0:
        async with aiosqlite.connect(DB_PATH_STATS) as db:
            await db.execute(
                "UPDATE mlab_users SET requests_count = requests_count + 1 WHERE telegram_id = ?",
                (telegram_id,)
            )
            await db.commit()
        return True, remaining - 1, limit, None
    else:
        message = (
            f"🚫 <b>Лимит исчерпан</b>\n\n"
            f"Ваш тариф: <b>{tier}</b>\n"
            f"Лимит: {limit} запросов в неделю\n"
            f"Использовано: {used}\n\n"
            f"Для продолжения работы оформите подписку."
        )
        return False, 0, limit, message


# ==========================================================
# 8А. ФУНКЦИИ ПОДДЕРЖКИ
# ==========================================================
def generate_support_ticket_id():
    """Генерирует уникальный ID обращения в поддержку (например, DB93331A)."""
    # Генерируем 8-значный ID из букв и цифр
    ticket_id = uuid.uuid4().hex[:8].upper()
    return f"#{ticket_id}"


async def handle_support_message(message: types.Message, state: FSMContext):
    """Обрабатывает сообщение пользователя в поддержку и отправляет уведомление админу."""
    user_id = message.from_user.id
    username = message.from_user.username or "-"
    user_text = message.text.strip()
    
    # Генерируем ID обращения
    ticket_id = generate_support_ticket_id()
    
    # Формируем время в МСК
    msk_time = datetime.now().strftime("%d.%m.%Y %H:%M")
    
    # Логируем обращение
    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=user_id,
        from_username=username,
        to_id=BOT_ID,
        to_username=None,
        direction="from_client",
        text=f"[ПОДДЕРЖКА {ticket_id}]: {user_text}",
        bot_id=BOT_ID
    )
    
    # Отправляем уведомление админу
    admin_notification = (
        f"🚨 <b>НОВЫЙ ЗАПРОС В ПОДДЕРЖКУ</b>\n\n"
        f"📌 ID обращения: <code>{ticket_id}</code>\n\n"
        f"👤 Пользователь: @{username}\n"
        f"🕐 Время: {msk_time} (МСК)\n\n"
        f"📝 Сообщение:\n"
        f"{user_text}"
    )
    
    try:
        await bot.send_message(
            chat_id=NOTIFY_CHAT_ID,
            text=admin_notification,
            parse_mode=ParseMode.HTML
        )
    except Exception as e:
        logger.error(f"[SUPPORT] Не удалось отправить уведомление админу: {e}")
    
    # Подтверждаем пользователю
    await send_and_log(
        user_id=user_id,
        username=username,
        text=(
            f"✅ <b>Ваше обращение принято!</b>\n\n"
            f"📌 Номер обращения: <code>{ticket_id}</code>\n"
            f"Мы ответим вам в ближайшее время.\n\n"
            f"Если нужно добавить информацию — просто напишите ответным сообщением."
        )
    )
    
    # Сбрасываем состояние
    await state.clear()
    logger.info(f"[SUPPORT] Обращение {ticket_id} от @{username} отправлено админу")


# ==========================================================
# 9. ЗАГРУЗКА ПРОМТОВ ИЗ ПАПКИ
# ==========================================================
_prompts_cache = {}

def load_prompts():
    """Загружает все .txt файлы из папки PROMPTS_DIR в кэш."""
    global _prompts_cache
    _prompts_cache = {}

    if not os.path.exists(PROMPTS_DIR):
        logger.warning(f"[PROMPTS] Папка не найдена: {PROMPTS_DIR}")
        return

    for filename in os.listdir(PROMPTS_DIR):
        if filename.endswith(".txt"):
            filepath = os.path.join(PROMPTS_DIR, filename)
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    name = filename[:-4]
                    _prompts_cache[name] = f.read().strip()
                    logger.info(f"[PROMPTS] Загружен: {name}")
            except Exception as e:
                logger.error(f"[PROMPTS] Ошибка загрузки {filename}: {e}")

    logger.info(f"[PROMPTS] Всего загружено: {len(_prompts_cache)} промтов")


def get_prompt(name: str, default: str = "") -> str:
    """Возвращает промт по имени из кэша."""
    return _prompts_cache.get(name, default)


# ==========================================================
# 10. ИНИЦИАЛИЗАЦИЯ БОТА И ДИСПЕТЧЕРА
# ==========================================================
bot = Bot(
    token=TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    timeout=10
)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)
router = Router()
dp.include_router(router)


# ==========================================================
# 11. ХЕНДЛЕРЫ
# ==========================================================
@router.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    """Приветствие и регистрация пользователя."""
    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=message.from_user.id,
        from_username=message.from_user.username,
        to_id=BOT_ID,
        to_username=None,
        direction="from_client",
        text=message.text,
        bot_id=BOT_ID
    )

    await save_user(
        telegram_id=message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
        last_name=message.from_user.last_name,
        bot_id=BOT_ID
    )

    # Уведомление админу о новом пользователе
    try:
        await bot.send_message(
            NOTIFY_CHAT_ID,
            f"📥 Новый пользователь зашел в Growth Marketing Lab\n\n"
            f"🔹 Пользователь: @{message.from_user.username or '-'}\n"
            f"🔹 Telegram ID: {message.from_user.id}",
            parse_mode=ParseMode.HTML
        )
    except Exception as e:
        logger.warning(f"Не удалось отправить уведомление о новом пользователе: {e}")

    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔍 Анализ конкурентов", callback_data="audit"))
    builder.row(InlineKeyboardButton(text="🎯 Воронки и стратегия", callback_data="funnel"))
    builder.row(InlineKeyboardButton(text="✍️ Создать рекламные тексты", callback_data="creative"))
    builder.row(InlineKeyboardButton(text="🖼️ Создать изображение для рекламы", callback_data="image"))

    await send_and_log(
        user_id=message.from_user.id,
        username=message.from_user.username,
        text=(
            "👋 Привет! Я <b>Growth</b> — ваш AI-ассистент для маркетинга.\n\n"
            "Превращаю рутину в готовые стратегии и креативы. Вот как я могу помочь прямо сейчас:\n\n"
            "• <b>Аудит сайта и позиционирование</b> — получите разбор конкурента «под микроскопом».\n"
            "• <b>Построение воронки продаж</b> — создам идеальную схему для вашего продукта на основе лучших практик рынка.\n"
            "• <b>Создание рекламных текстов</b> — от креативной идеи до готовых текстов под все форматы за 2 минуты.\n"
            "• <b>Генерация идей для изображений</b> — предложу визуальные концепции под ваш текст объявления.\n\n"
            "<b>Выберите, с чего начнем 👇</b>"
        ),
        reply_markup=builder.as_markup()
    )
    await state.set_state(Form.waiting_for_input)


# ==========================================================
# 11а. CALLBACK ОБРАБОТЧИКИ
# ==========================================================
@router.callback_query(F.data == "audit")
async def callback_audit(callback: types.CallbackQuery):
    """Обработка кнопки 'Анализ конкурентов'."""
    user_id = callback.from_user.id
    username = callback.from_user.username or "-"

    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=user_id,
        from_username=username,
        to_id=BOT_ID,
        to_username=None,
        direction="from_client",
        text="Нажал кнопку: 🔍 Анализ конкурентов",
        bot_id=BOT_ID
    )

    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔎 Полный аудит сайта", callback_data="audit_full"))
    builder.row(InlineKeyboardButton(text="📊 Позиционирование на рынке", callback_data="audit_positioning"))

    await send_and_log(
        user_id=user_id,
        username=username,
        text=(
            "Отлично. Давайте проведем разведку.\n\n"
            "Я могу копнуть в двух направлениях:\n\n"
            "<b>🔎 Полный аудит сайта</b>\n"
            "Я зайду на сайт как ваш тайный покупатель и маркетолог в одном лице.\n"
            "Пример запроса: «auditpro.ru»\n"
            "➜ Вы получите отчет по структуре, УТП, контенту и слабым местам.\n\n"
            "<b>📊 Позиционирование на рынке</b>\n"
            "Я посмотрю на компанию глазами вашего клиента: что о ней говорят и с кем сравнивают.\n"
            "Пример запроса: «Аудиторская фирма Профит» или их сайт.\n"
            "➜ Вы получите карту упоминаний, сравнение с 3 ключевыми конкурентами и выводы.\n\n"
            "<b>Выберите тип анализа:</b>"
        ),
        reply_markup=builder.as_markup()
    )
    await callback.answer()


@router.callback_query(F.data == "audit_full")
async def callback_audit_full(callback: types.CallbackQuery, state: FSMContext):
    """Обработка кнопки 'Полный аудит сайта'."""
    user_id = callback.from_user.id
    username = callback.from_user.username or "-"

    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=user_id,
        from_username=username,
        to_id=BOT_ID,
        to_username=None,
        direction="from_client",
        text="Нажал кнопку: 🔎 Полный аудит сайта",
        bot_id=BOT_ID
    )

    await state.update_data(current_task="audit_full")
    await state.set_state(Form.waiting_for_input)

    await send_and_log(
        user_id=user_id,
        username=username,
        text=(
            "Вы выбрали <b>полный аудит сайта</b>.\n\n"
            "Я проверю:\n"
            "• Структуру и навигацию\n"
            "• Ясность УТП и офферов\n"
            "• Контент и блог\n"
            "• Конверсионные элементы\n"
            "• Технические аспекты (SEO, скорость)\n\n"
            "<b>Просто отправьте мне ссылку на сайт.</b>\n"
            "Например: «https://netpeak.ru» или «auditpro.ru»\n\n"
            "⏳ Анализ займет 2-3 минуты."
        )
    )
    await callback.answer()


@router.callback_query(F.data == "audit_positioning")
async def callback_audit_positioning(callback: types.CallbackQuery, state: FSMContext):
    """Обработка кнопки 'Позиционирование на рынке'."""
    user_id = callback.from_user.id
    username = callback.from_user.username or "-"

    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=user_id,
        from_username=username,
        to_id=BOT_ID,
        to_username=None,
        direction="from_client",
        text="Нажал кнопку: 📊 Позиционирование на рынке",
        bot_id=BOT_ID
    )

    await state.update_data(current_task="audit_positioning")
    await state.set_state(Form.waiting_for_input)

    await send_and_log(
        user_id=user_id,
        username=username,
        text=(
            "Вы выбрали <b>анализ позиционирования</b>.\n\n"
            "Я найду:\n"
            "• Где о компании говорят (отзывы, статьи, соцсети)\n"
            "• С какими конкурентами её чаще всего сравнивают\n"
            "• Какие сильные и слабые стороны видят клиенты\n\n"
            "<b>Отправьте мне название компании или её сайт.</b>\n"
            "Например: «Тинькофф Бизнес» или «tinkoff.ru»\n\n"
            "⏳ Сбор данных займет 3-4 минуты."
        )
    )
    await callback.answer()


@router.callback_query(F.data == "funnel")
async def callback_funnel(callback: types.CallbackQuery, state: FSMContext):
    """Обработка кнопки 'Воронки и стратегия'."""
    user_id = callback.from_user.id
    username = callback.from_user.username or "-"

    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=user_id,
        from_username=username,
        to_id=BOT_ID,
        to_username=None,
        direction="from_client",
        text="Нажал кнопку: 🎯 Воронки и стратегия",
        bot_id=BOT_ID
    )

    await state.update_data(current_task="funnel")
    await state.set_state(Form.waiting_for_input)

    await send_and_log(
        user_id=user_id,
        username=username,
        text=(
            "Вы выбрали <b>воронки и стратегию</b>.\n\n"
            "Я помогу вам построить или улучшить воронку продаж, основанную на реальных данных конкурентов.\n\n"
            "<b>Укажите ваш продукт, услугу или нишу.</b>\n"
            "Чем конкретнее, тем точнее результат.\n\n"
            "<b>Примеры запросов:</b>\n"
            "• «Онлайн-курс по ментальной арифметике для детей»\n"
            "• «Услуги химчистки ковров в Москве»\n"
            "• «SaaS-платформа для управления задачами»\n\n"
            "<b>Что я сделаю:</b>\n"
            "Найду и проанализирую ТОП-10 сайтов по вашей теме.\n"
            "Расшифрую их воронки продаж: от первого касания до покупки.\n"
            "Соберу лучшие практики в идеальную схему для вашего продукта.\n"
            "Дам ссылки на примеры и поясню, что и почему стоит внедрить.\n\n"
            "<b>Отправьте мне ваш запрос, и приступим.</b>\n\n"
            "⏳ Время анализа: 4-5 минут."
        )
    )
    await callback.answer()


@router.callback_query(F.data == "creative")
async def callback_creative(callback: types.CallbackQuery, state: FSMContext):
    """Обработка кнопки 'Создать рекламные тексты'."""
    user_id = callback.from_user.id
    username = callback.from_user.username or "-"

    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=user_id,
        from_username=username,
        to_id=BOT_ID,
        to_username=None,
        direction="from_client",
        text="Нажал кнопку: ✍️ Создать рекламные тексты",
        bot_id=BOT_ID
    )

    await state.update_data(current_task="creative")
    await state.set_state(Form.waiting_for_input)

    await send_and_log(
        user_id=user_id,
        username=username,
        text=(
            "Вы выбрали <b>создание текстов и креативов</b>.\n\n"
            "Напишите, что вы хотите рекламировать (продукт, услугу, событие), "
            "и я сначала придумаю для вас несколько креативных идей, "
            "а затем подготовлю по ним готовые тексты для рекламы.\n\n"
            "<b>Пример запроса:</b>\n"
            "«Продвигать онлайн-курс по SMM для малого бизнеса»\n"
            "«Запустить рекламу на услуги юриста по банкротству»\n"
            "«Анонсировать новый фитнес-зал с бассейном»\n\n"
            "<b>Напишите ваш запрос в этот чат 👇</b>"
        )
    )
    await callback.answer()


@router.callback_query(F.data == "creative_regenerate")
async def callback_creative_regenerate(callback: types.CallbackQuery, state: FSMContext):
    """Обработка кнопки '🔄 Сгенерировать новые идеи'."""
    user_id = callback.from_user.id
    username = callback.from_user.username or "-"

    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=user_id,
        from_username=username,
        to_id=BOT_ID,
        to_username=None,
        direction="from_client",
        text="Нажал кнопку: 🔄 Сгенерировать новые идеи",
        bot_id=BOT_ID
    )

    state_data = await state.get_data()
    original_request = state_data.get("creative_request", "")

    if not original_request:
        await send_and_log(
            user_id=user_id,
            username=username,
            text="🚧 Ошибка: запрос не найден. Начните заново с кнопки '✍️ Создать рекламные тексты'."
        )
        await callback.answer()
        return

    await send_and_log(
        user_id=user_id,
        username=username,
        text="🔄 Генерирую новые 5 концепций..."
    )

    try:
        selected_model = await models.get_global_model_choice("creative")
        logger.info(f"[callback_creative_regenerate] selected_model: '{selected_model}'")

        prompt = await models.get_prompt("creative_ideas")
        full_prompt = f"{prompt}\n\n=== ЗАПРОС ===\n{original_request}"

        ideas_result = await models.call_text_model(
            prompt=full_prompt,
            model_id=selected_model,
            task_type="creative"
        )

        logger.info(f"[callback_creative_regenerate] Идеи получены: {len(ideas_result)} символов")

        # Отправляем идеи через MarkdownV2 (triple backticks работают)
        await send_ideas_markdown(user_id, username, ideas_result)

        kb = InlineKeyboardBuilder()
        kb.row(InlineKeyboardButton(text="🔄 Сгенерировать новые идеи", callback_data="creative_regenerate"))
        await send_and_log(
            user_id=user_id,
            username=username,
            text=(
                "✨ <b>Отлично! 5 новых креативных концепций готовы.</b>\n\n"
                "Каждая идея — готовое направление для вашей рекламной кампании.\n\n"
                "👉 <b>ЧТО ДАЛЬШЕ:</b>\n"
                "Выберите понравившуюся концепцию, скопируйте её и отправьте мне.\n"
                "Я сразу подготовлю полный пакет рекламных текстов.\n\n"
                "<b>Если ни одна идея не подошла</b>, нажмите кнопку ниже.\n"
                "Жду вашего выбора в чате 👇"
            ),
            reply_markup=kb.as_markup()
        )

    except Exception as e:
        logger.error(f"[callback_creative_regenerate] Ошибка: {e}")
        await send_and_log(
            user_id=user_id,
            username=username,
            text=f"🚧 Ошибка при генерации идей: {str(e)}"
        )

    await callback.answer()


@router.callback_query(F.data == "image")
async def callback_image(callback: types.CallbackQuery, state: FSMContext):
    """Обработка кнопки 'Создать изображение для рекламы'."""
    user_id = callback.from_user.id
    username = callback.from_user.username or "-"

    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=user_id,
        from_username=username,
        to_id=BOT_ID,
        to_username=None,
        direction="from_client",
        text="Нажал кнопку: 🖼️ Создать изображение для рекламы",
        bot_id=BOT_ID
    )

    await state.update_data(current_task="image")
    await state.set_state(Form.waiting_for_input)

    await send_and_log(
        user_id=user_id,
        username=username,
        text=(
            "Вы выбрали <b>создание изображения для рекламы</b>.\n\n"
            "Этот инструмент поможет вам перейти от текста к визуалу, который цепляет. Работаем в два этапа:\n\n"
            "1. <b>Вы отправляете мне текст вашего объявления или ключевой оффер.</b>\n"
            "2. <b>Я анализирую его и генерирую 3-5 визуальных идей</b> — конкретных описаний кадра, которые усилят ваше сообщение.\n"
            "3. <b>Вы выбираете идею, и я создаю по ней изображение.</b>\n\n"
            "<b>Опишите, что вы рекламируете, или вставьте ваш рекламный текст.</b>\n\n"
            "Примеры:\n"
            "• «Ремонт квартир с дизайнерским проектом в подарок»\n"
            "• «Мастер-класс по йоге для начинающих — первое занятие бесплатно»\n"
            "• «Продаём умные светильники с управлением со смартфона»\n\n"
            "Просто напишите в чат, и я придумаю, как это ярко показать."
        )
    )
    await callback.answer()


@router.callback_query(F.data == "video")
async def callback_video(callback: types.CallbackQuery, state: FSMContext):
    """Обработка кнопки 'Рекламное видео'."""
    user_id = callback.from_user.id
    username = callback.from_user.username or "-"

    await save_message(
        owner_telegram_id=BOT_ID,
        from_id=user_id,
        from_username=username,
        to_id=BOT_ID,
        to_username=None,
        direction="from_client",
        text="Нажал кнопку: 🎬 Рекламное видео",
        bot_id=BOT_ID
    )

    await state.update_data(current_task="video")
    await state.set_state(Form.waiting_for_input)

    await send_and_log(
        user_id=user_id,
        username=username,
        text=(
            "Вы выбрали <b>создание рекламного видео</b>.\n\n"
            "Я помогу создать видео для вашей рекламы. Просто опишите:\n\n"
            "• <b>Что вы рекламируете</b> — продукт, услугу, акцию\n"
            "• <b>Ключевое сообщение</b> — что нужно донести до клиента\n"
            "• <b>Стиль</b> — серьёзный, динамичный, юмористический и т.д.\n\n"
            "<b>Опишите вашу рекламную идею:</b>\n\n"
            "Примеры:\n"
            "• «Короткое видео для Instagram: показываем процесс готовки пиццы с хрустящей корочкой, тающий сыр, довольные клиенты»\n"
            "• «Ролик 15 секунд: бегущий человек опаздывает на встречу, достаёт телефон и заказывает такси через наше приложение»\n\n"
            "Я подберу лучшую модель и создам видео специально для вас."
        )
    )
    await callback.answer()


# ==========================================================
# 12. ФОНОВЫЕ ЗАДАЧИ
# ==========================================================
async def process_outgoing_messages():
    """Проверяет сообщения с direction='from_manager' для отправки клиенту."""
    while True:
        try:
            async with aiosqlite.connect(DB_PATH) as db:
                async with db.execute("""
                    SELECT id, to_id, to_username, text
                    FROM messages
                    WHERE direction = 'from_manager'
                    AND bot_id = ?
                    ORDER BY id ASC
                """, (BOT_ID,)) as cursor:
                    rows = await cursor.fetchall()
                    for row in rows:
                        msg_id, to_id, to_username, text = row
                        try:
                            await bot.send_message(
                                chat_id=to_id,
                                text=text,
                                parse_mode=ParseMode.HTML
                            )
                            await save_message(
                                owner_telegram_id=BOT_ID,
                                from_id=BOT_ID,
                                from_username=None,
                                to_id=to_id,
                                to_username=to_username,
                                direction="from_bot",
                                text=text,
                                bot_id=BOT_ID
                            )
                            await db.execute(
                                "UPDATE messages SET direction = 'delivered', error_text = NULL WHERE id = ?",
                                (msg_id,)
                            )
                            await db.commit()
                        except Exception as e:
                            err_text = str(e)
                            if "bot was blocked" in err_text or "chat not found" in err_text:
                                await db.execute(
                                    "UPDATE messages SET error_text = ? WHERE id = ?",
                                    ("blocked_by_user", msg_id)
                                )
                                await db.execute(
                                    "UPDATE users SET is_deleted = 1 WHERE telegram_id = ?",
                                    (to_id,)
                                )
                            else:
                                await db.execute(
                                    "UPDATE messages SET error_text = ? WHERE id = ?",
                                    (err_text, msg_id)
                                )
                            await db.commit()
        except Exception as ex:
            logger.error(f"Ошибка polling: {ex}")
        await asyncio.sleep(1)


# ==========================================================
# 13. ЗАПУСК БОТА
# ==========================================================
async def main():
    await init_stats_db()
    await models.init_global_model_db()
    await payments.init_payments_db()
    load_prompts()
    asyncio.create_task(process_outgoing_messages())

    await bot.set_my_commands([
        types.BotCommand(command="start", description="👋 Что умеет бот"),
        types.BotCommand(command="account", description="👤 Мой профиль"),
        types.BotCommand(command="premium", description="🔥 Премиум"),
        types.BotCommand(command="audit", description="🔍 Полный аудит сайта"),
        types.BotCommand(command="positioning", description="📊 Позиционирование на рынке"),
        types.BotCommand(command="funnel", description="🎯 Воронки и стратегия"),
        types.BotCommand(command="text", description="✍️ Создать рекламные тексты"),
        types.BotCommand(command="image", description="🖼️ Создать изображение"),
        types.BotCommand(command="video", description="🎬 Рекламное видео"),
        types.BotCommand(command="privacy", description="📝 Пользовательское соглашение"),
        types.BotCommand(command="help", description="🆘 Помощь"),
        types.BotCommand(command="stats", description="📈 Статистика (админ)"),
    ])

    @router.message(Command("account"))
    async def cmd_account(message: types.Message):
        user_id = message.from_user.id
        username = message.from_user.username or "-"
        first_name = message.from_user.first_name or "Пользователь"

        # Создаём пользователя если его нет
        await create_user_if_not_exists(user_id, username, first_name)

        # Получаем статистику пользователя
        user_stats = await get_user_stats(user_id)
        request_stats = await get_user_request_stats(user_id, days=30)

        # Формируем статистику по типам
        stats_lines = []
        for task_type, display_name in TASK_TYPE_NAMES.items():
            count = request_stats.get(task_type, 0)
            stats_lines.append(f"{display_name}: <b>{count}</b>")

        stats_text = "\n".join(stats_lines)

        # Тариф и лимиты из БД (с учётом месячного сброса)
        tier = user_stats.get("subscription_tier", "free") if user_stats else "free"
        tier_name = {"free": "FREE", "premium": "PREMIUM", "premium_x2": "PREMIUM X2"}.get(tier, tier.upper())
        used = user_stats.get("requests_count", 0) if user_stats else 0
        limit = SUBSCRIPTION_LIMITS.get(tier, 10)
        
        # Формируем сообщение
        account_text = (
            f"📊 <b>ВАША СТАТИСТИКА</b>\n\n"
            f"Тариф: <b>{tier_name}</b> ({used}/{limit} в месяц)\n\n"
            f"<b>ПО ТИПАМ ЗАПРОСОВ:</b>\n\n"
            f"{stats_text}\n\n"
            f"Нужно больше? Подключите /premium"
        )

        await send_and_log(
            user_id=user_id,
            username=username,
            text=account_text
        )

    @router.message(Command("premium"))
    async def cmd_premium(message: types.Message):
        user_id = message.from_user.id
        username = message.from_user.username or "-"

        premium_text = (
            "🎁 <b>Премиум-подписка</b>\n\n"
            "Расширьте возможности бота с Premium-подпиской:\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "<b>БЕСПЛАТНО</b> — навсегда 🔓\n"
            "• 10 запросов в месяц\n"
            "• Все сервисы анализа\n"
            "• Поддержка в Telegram\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "<b>ПРЕМИУМ</b> — 390 ₽/месяц 💎\n"
            "• 100 запросов в месяц\n"
            "• Все сервисы анализа\n"
            "• Приоритетная поддержка\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "<b>ПРЕМИУМ X2</b> — 590 ₽/месяц 👑\n"
            "• 200 запросов в месяц\n"
            "• Все сервисы анализа\n"
            "• Максимальный приоритет\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "Выберите тариф:"
        )

        # Создаём клавиатуру с кнопками
        kb = InlineKeyboardBuilder()
        kb.row(InlineKeyboardButton(text="💎 Премиум (390₽)", callback_data="buy_premium"))
        kb.row(InlineKeyboardButton(text="👑 Премиум X2 (690₽)", callback_data="buy_premium_x2"))

        await send_and_log(
            user_id=user_id,
            username=username,
            text=premium_text,
            reply_markup=kb.as_markup()
        )

    @router.callback_query(lambda c: c.data.startswith("buy_"))
    async def callback_buy_premium(callback: CallbackQuery):
        """Обработка нажатия кнопок покупки Premium."""
        user_id = callback.from_user.id
        username = callback.from_user.username or "-"
        tier = callback.data.replace("buy_", "")  # premium или premium_x2
        
        if tier == "premium":
            tier_name = "ПРЕМИУМ"
            # Тестовый режим — 1 рубль, иначе реальная цена
            if payments.ROBOKASSA_CONFIG.get("test_mode", True):
                price = 1
                price_display = "1 ₽ (ТЕСТ)"
            else:
                price = payments.TARIFF_PRICES.get("premium", 390)
                price_display = f"{price} ₽"
            limit = "100"
        else:
            tier_name = "ПРЕМИУМ X2"
            if payments.ROBOKASSA_CONFIG.get("test_mode", True):
                price = 1
                price_display = "1 ₽ (ТЕСТ)"
            else:
                price = payments.TARIFF_PRICES.get("premium_x2", 590)
                price_display = f"{price} ₽"
            limit = "200"
        
        # 1. Создаём запись о платеже в БД (получаем invoice_id)
        invoice_id = await payments.create_payment_record(user_id, tier, price)
        
        # 2. Генерируем ссылку для оплаты
        payment_url = payments.generate_payment_link(invoice_id, price, username, tier)
        
        # Формируем сообщение с информацией о тарифе и ссылкой
        message_text = (
            f"💳 <b>Оформление подписки: {tier_name}</b>\n\n"
            f"Лимит: <b>{limit} запросов</b> в месяц\n"
            f"Стоимость: <b>{price_display}</b>\n\n"
            f"Для продолжения нажмите на кнопку ниже и следуйте инструкциям платёжной системы.\n\n"
            f"<a href=\"{payment_url}\">🔗 Перейти к оплате</a>\n\n"
            f"<i>После успешной оплаты ваш тариф будет активирован автоматически.</i>"
        )
        
        await callback.message.answer(message_text, parse_mode=ParseMode.HTML)
        await callback.answer()

    @router.message(Command("pay_premium"))
    async def cmd_pay_premium(message: types.Message):
        """Команда /pay_premium — прямой переход к оплате."""
        user_id = message.from_user.id
        username = message.from_user.username or "-"
        
        # Создаём клавиатуру с выбором тарифа
        kb = InlineKeyboardBuilder()
        kb.row(InlineKeyboardButton(text="💎 Премиум (390₽)", callback_data="buy_premium"))
        kb.row(InlineKeyboardButton(text="👑 Премиум X2 (690₽)", callback_data="buy_premium_x2"))
        
        await send_and_log(
            user_id=user_id,
            username=username,
            text="💳 <b>Выберите тариф для оплаты:</b>",
            reply_markup=kb.as_markup()
        )

    @router.message(Command("test_pay"))
    async def cmd_test_pay(message: types.Message):
        """Команда /test_pay — тестирование оплаты 1 рубль."""
        user_id = message.from_user.id
        username = message.from_user.username or "-"
        
        # Создаём клавиатуру
        kb = InlineKeyboardBuilder()
        kb.row(InlineKeyboardButton(text="💰 Оплатить 1 рубль", callback_data="test_pay_1"))
        
        await send_and_log(
            user_id=user_id,
            username=username,
            text="🧪 <b>ТЕСТОВЫЙ РЕЖИМ ОПЛАТЫ</b>\n\n"
                 "Это пробный платёж на 1 рубль для проверки работы системы.\n\n"
                 "❌ Тариф НЕ будет активирован\n"
                 "✅ Придёт уведомление об успешной оплате\n\n"
                 "<i>Нажмите кнопку ниже для перехода к оплате:</i>",
            reply_markup=kb.as_markup()
        )

    @router.callback_query(lambda c: c.data == "test_pay_1")
    async def callback_test_pay(callback: CallbackQuery):
        """Обработка нажатия кнопки тестовой оплаты."""
        user_id = callback.from_user.id
        username = callback.from_user.username or "-"
        
        # Генерируем ссылку на оплату 1 рубль
        payment_url = payments.generate_test_payment_link(user_id, username)
        
        message_text = (
            "💳 <b>Тестовый платёж</b>\n\n"
            "Сумма: <b>1 рубль</b>\n\n"
            f"<a href=\"{payment_url}\">🔗 Перейти к оплате</a>\n\n"
            "<i>После оплаты проверьте получение уведомления в боте.</i>"
        )
        
        await callback.message.answer(message_text, parse_mode=ParseMode.HTML)
        await callback.answer()

    @router.message(Command("audit"))
    async def cmd_audit(message: types.Message, state: FSMContext):
        user_id = message.from_user.id
        username = message.from_user.username or "-"

        await save_message(
            owner_telegram_id=BOT_ID,
            from_id=user_id,
            from_username=username,
            to_id=BOT_ID,
            to_username=None,
            direction="from_client",
            text="Команда: /audit",
            bot_id=BOT_ID
        )

        await state.update_data(current_task="audit_full")
        await state.set_state(Form.waiting_for_input)

        await send_and_log(
            user_id=user_id,
            username=username,
            text=(
                "Вы выбрали <b>полный аудит сайта</b>.\n\n"
                "Я проверю:\n"
                "• Структуру и навигацию\n"
                "• Ясность УТП и офферов\n"
                "• Контент и блог\n"
                "• Конверсионные элементы\n"
                "• Технические аспекты (SEO, скорость)\n\n"
                "<b>Просто отправьте мне ссылку на сайт.</b>\n"
                "Например: «https://netpeak.ru» или «auditpro.ru»\n\n"
                "⏳ Анализ займет 2-3 минуты."
            )
        )

    @router.message(Command("funnel"))
    async def cmd_funnel(message: types.Message, state: FSMContext):
        user_id = message.from_user.id
        username = message.from_user.username or "-"

        await save_message(
            owner_telegram_id=BOT_ID,
            from_id=user_id,
            from_username=username,
            to_id=BOT_ID,
            to_username=None,
            direction="from_client",
            text="Команда: /funnel",
            bot_id=BOT_ID
        )

        await state.update_data(current_task="funnel")
        await state.set_state(Form.waiting_for_input)

        await send_and_log(
            user_id=user_id,
            username=username,
            text=(
                "Вы выбрали <b>воронки и стратегию</b>.\n\n"
                "Я помогу вам построить или улучшить воронку продаж, основанную на реальных данных конкурентов.\n\n"
                "<b>Укажите ваш продукт, услугу или нишу.</b>\n"
                "Чем конкретнее, тем точнее результат.\n\n"
                "<b>Примеры запросов:</b>\n"
                "• «Онлайн-курс по ментальной арифметике для детей»\n"
                "• «Услуги химчистки ковров в Москве»\n"
                "• «SaaS-платформа для управления задачами»\n\n"
                "<b>Что я сделаю:</b>\n"
                "Найду и проанализирую ТОП-10 сайтов по вашей теме.\n"
                "Расшифрую их воронки продаж: от первого касания до покупки.\n"
                "Соберу лучшие практики в идеальную схему для вашего продукта.\n"
                "Дам ссылки на примеры и поясню, что и почему стоит внедрить.\n\n"
                "<b>Отправьте мне ваш запрос, и приступим.</b>\n\n"
                "⏳ Время анализа: 4-5 минут."
            )
        )

    @router.message(Command("text"))
    async def cmd_text(message: types.Message, state: FSMContext):
        user_id = message.from_user.id
        username = message.from_user.username or "-"

        await save_message(
            owner_telegram_id=BOT_ID,
            from_id=user_id,
            from_username=username,
            to_id=BOT_ID,
            to_username=None,
            direction="from_client",
            text="Команда: /text",
            bot_id=BOT_ID
        )

        await state.update_data(current_task="creative")
        await state.set_state(Form.waiting_for_input)

        await send_and_log(
            user_id=user_id,
            username=username,
            text=(
                "Вы выбрали <b>создание текстов и креативов</b>.\n\n"
                "Напишите, что вы хотите рекламировать (продукт, услугу, событие), "
                "и я сначала придумаю для вас несколько креативных идей, "
                "а затем подготовлю по ним готовые тексты для рекламы.\n\n"
                "<b>Пример запроса:</b>\n"
                "«Продвигать онлайн-курс по SMM для малого бизнеса»\n"
                "«Запустить рекламу на услуги юриста по банкротству»\n"
                "«Анонсировать новый фитнес-зал с бассейном»\n\n"
                "<b>Напишите ваш запрос в этот чат 👇</b>"
            )
        )

    @router.message(Command("image"))
    async def cmd_image(message: types.Message, state: FSMContext):
        user_id = message.from_user.id
        username = message.from_user.username or "-"

        await save_message(
            owner_telegram_id=BOT_ID,
            from_id=user_id,
            from_username=username,
            to_id=BOT_ID,
            to_username=None,
            direction="from_client",
            text="Команда: /image",
            bot_id=BOT_ID
        )

        await state.update_data(current_task="image")
        await state.set_state(Form.waiting_for_input)

        await send_and_log(
            user_id=user_id,
            username=username,
            text=(
                "Вы выбрали <b>создание изображения для рекламы</b>.\n\n"
                "Этот инструмент поможет вам перейти от текста к визуалу, который цепляет. Работаем в два этапа:\n\n"
                "1. <b>Вы отправляете мне текст вашего объявления или ключевой оффер.</b>\n"
                "2. <b>Я анализирую его и генерирую 3-5 визуальных идей</b> — конкретных описаний кадра, которые усилят ваше сообщение.\n"
                "3. <b>Вы выбираете идею, и я создаю по ней изображение.</b>\n\n"
                "<b>Опишите, что вы рекламируете, или вставьте ваш рекламный текст.</b>\n\n"
                "Примеры:\n"
                "• «Ремонт квартир с дизайнерским проектом в подарок»\n"
                "• «Мастер-класс по йоге для начинающих — первое занятие бесплатно»\n"
                "• «Продаём умные светильники с управлением со смартфона»\n\n"
                "Просто напишите в чат, и я придумаю, как это ярко показать."
            )
        )

    # Поддержка текстовой кнопки в ReplyKeyboard (нажатие кнопки под полем ввода)
    @router.message(lambda m: m.text in ("🖼️ Создать изображение", "🖼️ Создать изображение для рекламы"))
    async def msg_image_from_text(message: types.Message, state: FSMContext):
        """Обрабатывает нажатие текстовой (reply) кнопки - делегирует к /image"""
        await cmd_image(message, state)

    # Более общий обработчик — срабатывает на любые текстовые сообщения, содержащие
    # фразу «создать изображение» (без учета эмодзи/вариаций) — повышает надёжность
    @router.message(lambda m: isinstance(m.text, str) and "создать изображение" in m.text.lower())
    async def msg_image_keyword(message: types.Message, state: FSMContext):
        logger.info(f"[msg_image_keyword] Текстовая кнопка/сообщение для создания изображения: '{message.text[:50]}'")
        await cmd_image(message, state)

    @router.message(Command("positioning"))
    async def cmd_positioning(message: types.Message, state: FSMContext):
        user_id = message.from_user.id
        username = message.from_user.username or "-"

        await save_message(
            owner_telegram_id=BOT_ID,
            from_id=user_id,
            from_username=username,
            to_id=BOT_ID,
            to_username=None,
            direction="from_client",
            text="Команда: /positioning",
            bot_id=BOT_ID
        )

        await state.update_data(current_task="audit_positioning")
        await state.set_state(Form.waiting_for_input)

        await send_and_log(
            user_id=user_id,
            username=username,
            text="📊 <b>Позиционирование на рынке</b>\n\n"
                 "Я посмотрю на компанию глазами вашего клиента: что о ней говорят и с кем сравнивают.\n\n"
                 "<b>Пример запроса:</b> «Аудиторская фирма Профит» или их сайт.\n\n"
                 "<b>Что вы получите:</b>\n"
                 "• Карту упоминаний компании\n"
                 "• Сравнение с 3 ключевыми конкурентами\n"
                 "• Выводы по позиционированию\n\n"
                 "<b>Введите название компании или URL сайта:</b>"
        )

    @router.message(Command("video"))
    async def cmd_video(message: types.Message, state: FSMContext):
        user_id = message.from_user.id
        username = message.from_user.username or "-"

        await save_message(
            owner_telegram_id=BOT_ID,
            from_id=user_id,
            from_username=username,
            to_id=BOT_ID,
            to_username=None,
            direction="from_client",
            text="Команда: /video",
            bot_id=BOT_ID
        )

        await send_and_log(
            user_id=user_id,
            username=username,
            text="🎬 <b>Рекламное видео</b>\n\n"
                 "Этот инструмент поможет создать видео для вашей рекламы. Работаем в два этапа:\n\n"
                 "1. <b>Вы описываете ваш продукт, услугу или ключевое сообщение.</b>\n"
                 "2. <b>Я подбираю лучшую модель и генерирую видео</b> — от коротких рекламных роликов до презентационных видео.\n\n"
                 "<b>Опишите, что хотите показать в видео:</b>"
        )

        await state.update_data(current_task="video")
        await state.set_state(Form.waiting_for_input)

    @router.message(Command("privacy"))
    async def cmd_privacy(message: types.Message):
        privacy_text = (
            "📄 <b>Политика конфиденциальности</b>\n\n"
            "Неретина Елена Александровна (ИНН 010516304048, ОГРНИП 321237500389434)\n\n"
            "Нажимая «Оплатить», вы принимаете условия:\n"
            "1️⃣ Исполнитель оказывает выбранную услугу после успешной оплаты.\n"
            "2️⃣ Стоимость и описание услуги указаны в боте.\n"
            "3️⃣ Оплата через Robokassa, все платежи защищены.\n"
            "4️⃣ Возврат возможен только при неоказании услуги по вине Исполнителя.\n"
            "5️⃣ Договор считается заключённым с момента оплаты.\n"
            "6️⃣ Вы даёте согласие на обработку своих персональных данных в целях оказания услуги.\n\n"
            "💬 По всем вопросам: @Lex_Penkin\n\n"
            "👉 <a href='https://mvp.marketingtime24.ru/offer.html'>Полная версия оферты</a>"
        )
        await send_and_log(
            user_id=message.from_user.id,
            username=message.from_user.username,
            text=privacy_text
        )

    @router.message(Command("help"))
    async def cmd_help(message: types.Message, state: FSMContext):
        """Команда /help — обращение в поддержку."""
        user_id = message.from_user.id
        username = message.from_user.username or "-"
        
        # Логируем команду
        await save_message(
            owner_telegram_id=BOT_ID,
            from_id=user_id,
            from_username=username,
            to_id=BOT_ID,
            to_username=None,
            direction="from_client",
            text="Команда: /help",
            bot_id=BOT_ID
        )
        
        # Устанавливаем состояние поддержки
        await state.set_state(Form.waiting_for_support_message)
        
        # Запрашиваем текст обращения
        await send_and_log(
            user_id=user_id,
            username=username,
            text=(
                "🆘 <b>Служба поддержки</b>\n\n"
                "Опишите вашу проблему или вопрос, и мы свяжемся с вами.\n\n"
                "📝 Напишите сообщение ниже:"
            )
        )

    @router.message(StateFilter(Form.waiting_for_support_message))
    async def support_message_handler(message: types.Message, state: FSMContext):
        """Обрабатывает текст обращения в поддержку."""
        await handle_support_message(message, state)

    @router.message(Command("stats"))
    async def cmd_stats(message: types.Message):
        """Команда /stats — статистика для админа."""
        user_id = message.from_user.id
        username = message.from_user.username or "-"

        if not is_admin(user_id):
            await send_and_log(
                user_id=user_id,
                username=username,
                text="🚫 <b>Доступ запрещён</b>\n\nЭта команда доступна только администраторам."
            )
            return

        # Получаем глобальную статистику
        stats = await get_global_stats(days=7)

        # Формируем статистику по типам
        total_requests = stats["total_requests"]
        requests_by_type = stats["requests_by_type"]

        # Сортируем по популярности
        sorted_types = sorted(requests_by_type.items(), key=lambda x: x[1], reverse=True)

        # Формируем проценты и строки
        type_lines = []
        for task_type, count in sorted_types:
            percentage = (count / total_requests * 100) if total_requests > 0 else 0
            display_name = TASK_TYPE_NAMES.get(task_type, task_type)
            type_lines.append(f"{display_name}: <b>{count}</b> ({percentage:.1f}%)")

        types_text = "\n".join(type_lines) if type_lines else "Нет данных"

        stats_text = (
            f"📈 <b>СТАТИСТИКА БОТА</b>\n\n"
            f"За последние <b>7 дней</b>:\n\n"
            f"👥 <b>ПОЛЬЗОВАТЕЛИ</b>\n"
            f"Всего пользователей: <b>{stats['total_users']}</b>\n"
            f"Активных: <b>{stats['active_users']}</b>\n\n"
            f"📊 <b>ЗАПРОСЫ</b>\n"
            f"Всего запросов: <b>{total_requests}</b>\n\n"
            f"<b>ПО ТИПАМ:</b>\n"
            f"{types_text}"
        )

        await send_and_log(
            user_id=user_id,
            username=username,
            text=stats_text
        )

    # ==========================================================
    # 14. АДМИН-КОМАНДА /model
    # ==========================================================
    def is_admin(user_id: int) -> bool:
        if not ADMIN_IDS:
            return False
        admin_list = [int(x.strip()) for x in ADMIN_IDS.split(",") if x.strip().isdigit()]
        return user_id in admin_list

    @router.message(Command("model"))
    async def cmd_model(message: types.Message):
        user_id = message.from_user.id

        if not is_admin(user_id):
            await send_and_log(
                user_id=user_id,
                username=message.from_user.username,
                text="🚫 <b>Доступ запрещён</b>\n\nЭта команда доступна только администраторам."
            )
            return

        current_audit = models.get_model_name("audit", await models.get_global_model_choice("audit"))
        current_positioning = models.get_model_name("positioning", await models.get_global_model_choice("positioning"))
        current_funnel = models.get_model_name("funnel", await models.get_global_model_choice("funnel"))
        current_creative = models.get_model_name("creative", await models.get_global_model_choice("creative"))
        current_image = models.get_model_name("image", await models.get_global_model_choice("image"))
        current_video = models.get_model_name("video", await models.get_global_model_choice("video"))

        kb1 = InlineKeyboardBuilder()
        kb1.row(InlineKeyboardButton(text="Изменить модель", callback_data="model_change_audit"))
        await send_and_log(
            user_id=user_id,
            username=message.from_user.username,
            text=f"<b>🔍 Полный аудит сайта</b>\n\nТекущая модель: {current_audit}\n\nДоступные модели:\n• MiniMAx M2.1 — для аналитики\n• GPT-OSS 120B — общая\n• DeepSeek V3.2 — сложные задачи\n• Llama 3.3 70B — диалоги",
            reply_markup=kb1.as_markup()
        )

        kb2 = InlineKeyboardBuilder()
        kb2.row(InlineKeyboardButton(text="Изменить модель", callback_data="model_change_positioning"))
        await send_and_log(
            user_id=user_id,
            username=message.from_user.username,
            text=f"<b>📊 Позиционирование на рынке</b>\n\nТекущая модель: {current_positioning}\n\nДоступные модели:\n• 🗿 MiniMAx M2.1 — быстрый анализ\n• 🦙 Llama 3.3 70B — диалоги\n• 🚀 GPT-OSS 120B — продакшн\n• 🐉 DeepSeek V3.2 — сложные задачи",
            reply_markup=kb2.as_markup()
        )

        kb3 = InlineKeyboardBuilder()
        kb3.row(InlineKeyboardButton(text="Изменить модель", callback_data="model_change_funnel"))
        await send_and_log(
            user_id=user_id,
            username=message.from_user.username,
            text=f"<b>🎯 Воронки и стратегия</b>\n\nТекущая модель: {current_funnel}\n\nДоступные модели:\n• GPT-OSS 120B — продакшн\n• Llama 3.3 70B — диалоги\n• DeepSeek V3.2 — сложные задачи\n• MiniMAx M2.1 — быстрый анализ",
            reply_markup=kb3.as_markup()
        )

        kb4 = InlineKeyboardBuilder()
        kb4.row(InlineKeyboardButton(text="Изменить модель", callback_data="model_change_creative"))
        await send_and_log(
            user_id=user_id,
            username=message.from_user.username,
            text=f"<b>✍️ Рекламные тексты</b>\n\nТекущая модель: {current_creative}\n\nДоступные модели:\n• Llama 3.3 70B — диалоги\n• GPT-OSS 120B — продакшн\n• DeepSeek V3.2 — сложные задачи\n• MiniMAx M2.1 — быстрый анализ",
            reply_markup=kb4.as_markup()
        )

        kb5 = InlineKeyboardBuilder()
        kb5.row(InlineKeyboardButton(text="Изменить движок", callback_data="model_change_image"))
        await send_and_log(
            user_id=user_id,
            username=message.from_user.username,
            text=f"<b>🎨 Изображения</b>\n\nТекущий движок: {current_image}\n\nДоступные модели:\n• FLUX 2-dev Turbo — быстрая генерация\n• FLUX Midjourney Mix — стиль Midjourney\n• Qwen Image Edit — редактирование\n• Midjourney/FLUX — базовый FLUX",
            reply_markup=kb5.as_markup()
        )

        kb6 = InlineKeyboardBuilder()
        kb6.row(InlineKeyboardButton(text="Изменить модель", callback_data="model_change_video"))
        await send_and_log(
            user_id=user_id,
            username=message.from_user.username,
            text=f"<b>🎬 Видео</b>\n\nТекущая модель: {current_video}\n\nДоступные модели:\n• HunyuanVideo 1.5 — высокое качество\n• Wan-AI T2V 14B — 14B параметров",
            reply_markup=kb6.as_markup()
        )

    # ==========================================================
    # 14а. КОМАНДА /statusmodel — РЕАЛЬНАЯ ПРОВЕРКА МОДЕЛЕЙ
    # ==========================================================
    @router.message(Command("statusmodel"))
    async def cmd_statusmodel(message: types.Message):
        user_id = message.from_user.id
        username = message.from_user.username or "-"

        if not is_admin(user_id):
            await send_and_log(
                user_id=user_id,
                username=username,
                text="🚫 <b>Доступ запрещён</b>\n\nЭта команда только для админов."
            )
            return

        # Отправляем сообщение о начале проверки
        status_msg = await send_and_log(
            user_id=user_id,
            username=username,
            text="🔄 <b>Проверяю работоспособность моделей...</b>\n\n⏳ Это займёт до 15 секунд"
        )

        # Выполняем реальную проверку всех моделей
        logger.info(f"[cmd_statusmodel] Запускаем проверку всех моделей")
        model_results = await models.test_all_models()

        # Формируем результат
        status_text = "<b>📊 СТАТУС МОДЕЛЕЙ AI</b>\n"
        status_text += "<i>Проверка выполнена реальными запросами</i>\n\n"

        # Hugging Face модели
        hf_models = model_results.get("huggingface", [])
        if hf_models:
            status_text += "<b>📡 Hugging Face Router</b>\n"
            status_text += "─" * 28 + "\n"

            # Сортируем: работающие первыми
            working = [m for m in hf_models if m.is_alive]
            failed = [m for m in hf_models if not m.is_alive]

            for status in working:
                status_text += models.format_health_status(status) + "\n\n"

            for status in failed:
                status_text += models.format_health_status(status) + "\n\n"
        else:
            status_text += "<b>📡 Hugging Face Router</b>\n"
            status_text += "─" * 28 + "\n"
            status_text += "⚪️ Модели HF не проверялись\n\n"

        # OpenRouter модели
        or_models = model_results.get("openrouter", [])
        if or_models:
            status_text += "<b>🔗 OpenRouter</b>\n"
            status_text += "─" * 28 + "\n"

            working = [m for m in or_models if m.is_alive]
            failed = [m for m in or_models if not m.is_alive]

            for status in working:
                status_text += models.format_health_status(status) + "\n\n"

            for status in failed:
                status_text += models.format_health_status(status) + "\n\n"
        else:
            status_text += "<b>🔗 OpenRouter</b>\n"
            status_text += "─" * 28 + "\n"
            status_text += "⚪️ Модели OR не проверялись\n\n"

        # Медиа модели (заглушки)
        status_text += "<b>🎨 МЕДИА МОДЕЛИ</b>\n"
        status_text += "─" * 28 + "\n"

        # Изображения
        if models.AVAILABLE_IMAGE_MODELS:
            first_image = list(models.AVAILABLE_IMAGE_MODELS.values())[0]
            status_text += f"⚪️ {html.escape(first_image.get('name', 'Изображения'))}\n"
            status_text += "   <i>Генерация изображений — в разработке</i>\n\n"

        # Видео
        if models.AVAILABLE_VIDEO_MODELS:
            first_video = list(models.AVAILABLE_VIDEO_MODELS.values())[0]
            status_text += f"⚪️ {html.escape(first_video.get('name', 'Видео'))}\n"
            status_text += "   <i>Генерация видео — в разработке</i>\n\n"

        # Легенда
        status_text += "─" * 28 + "\n"
        status_text += "<b>ЛЕГЕНДА:</b>\n"
        status_text += "🟢 Работает (быстро &lt;3с)\n"
        status_text += "🟡 Работает (медленно &gt;3с)\n"
        status_text += "🔴 Ошибка (timeout/auth/API)\n"
        status_text += "\n<i>Все модели бесплатные (Hugging Face + OpenRouter)</i>"

        # Обновляем сообщение с результатами
        try:
            await bot.edit_message_text(
                chat_id=user_id,
                message_id=status_msg.message_id,
                text=status_text,
                parse_mode=ParseMode.HTML
            )
        except Exception as e:
            logger.error(f"[cmd_statusmodel] Ошибка редактирования сообщения: {e}")
            # Если нельзя редактировать — отправляем новое (без fix_and_sanitize_html!)
            await bot.send_message(
                chat_id=user_id,
                text=status_text,
                parse_mode=ParseMode.HTML
            )

        logger.info(f"[cmd_statusmodel] Проверка завершена, результаты отправлены")

    # === Callback: Изменение модели для задачи ===
    @router.callback_query(F.data.startswith("model_change_"))
    async def callback_model_change(callback: types.CallbackQuery, state: FSMContext):
        task_type = callback.data.replace("model_change_", "")
        user_id = callback.from_user.id
        username = callback.from_user.username or "-"

        task_names = {
            "audit": "🔍 Полный аудит сайта",
            "positioning": "📊 Позиционирование на рынке",
            "funnel": "🎯 Воронки и стратегия",
            "creative": "✍️ Рекламные тексты",
            "image": "🎨 Изображения для рекламы",
            "video": "🎬 Рекламное видео"
        }
        task_name = task_names.get(task_type, "Задача")

        if task_type == "video":
            models_list = [
                ("hunyuan_video", "🎬 HunyuanVideo 1.5"),
                ("wan_ai_video", "🎥 Wan-AI T2V 14B")
            ]
        elif task_type == "image":
            # Dynamically build image models list from AVAILABLE_IMAGE_MODELS
            models_dict = models.get_all_models_for_task_type("image")
            models_list = [(model_id, model_obj.name) for model_id, model_obj in models_dict.items()]
        elif task_type == "positioning":
            models_list = [
                ("minimax_m21", "🗿 MiniMAx M2.1"),
                ("llama_3_3_70b", "🦙 Llama 3.3 70B"),
                ("gpt_oss_120b", "🚀 GPT-OSS 120B"),
                ("deepseek_v3", "🐉 DeepSeek V3.2")
            ]
        elif task_type == "funnel":
            models_list = [
                ("minimax_m21", "🗿 MiniMAx M2.1"),
                ("gpt_oss_120b", "🚀 GPT-OSS 120B"),
                ("deepseek_v3", "🐉 DeepSeek V3.2"),
                ("llama_3_3_70b", "🦙 Llama 3.3 70B")
            ]
        elif task_type == "creative":
            models_list = [
                ("llama_3_3_70b", "🦙 Llama 3.3 70B"),
                ("gpt_oss_120b", "🚀 GPT-OSS 120B"),
                ("deepseek_v3", "🐉 DeepSeek V3.2")
            ]
        else:
            models_list = [
                ("minimax_m21", "🗿 MiniMAx M2.1"),
                ("gpt_oss_120b", "🚀 GPT-OSS 120B"),
                ("deepseek_v3", "🐉 DeepSeek V3.2"),
                ("llama_3_3_70b", "🦙 Llama 3.3 70B")
            ]

        builder = InlineKeyboardBuilder()
        for model_id, model_name in models_list:
            builder.row(InlineKeyboardButton(
                text=model_name,
                callback_data=f"model_select_{task_type}_{model_id}"
            ))

        select_message = await send_and_log(
            user_id=user_id,
            username=username,
            text=f"⚙️ <b>Выберите модель для «{task_name}»:</b>",
            reply_markup=builder.as_markup()
        )

        await state.update_data(model_select_message_id=select_message.message_id)
        await callback.answer()

    # === Callback: Выбор конкретной модели ===
    @router.callback_query(F.data.startswith("model_select_"))
    async def callback_model_select(callback: types.CallbackQuery, state: FSMContext):
        data_parts = callback.data.replace("model_select_", "").split("_")
        task_type = data_parts[0]
        model_id = "_".join(data_parts[1:])

        user_id = callback.from_user.id
        username = callback.from_user.username or "-"

        task_names = {
            "audit": "🔍 Полный аудит сайта",
            "positioning": "📊 Позиционирование на рынке",
            "funnel": "🎯 Воронки и стратегия",
            "creative": "✍️ Рекламные тексты",
            "image": "🎨 Изображения для рекламы",
            "video": "🎬 Рекламное видео"
        }
        task_name = task_names.get(task_type, "Задача")

        model_name = models.get_model_name(task_type, model_id)
        await models.save_global_model_choice(task_type, model_id)

        try:
            data = await state.get_data()
            select_msg_id = data.get("model_select_message_id")
            if select_msg_id:
                try:
                    await callback.message.bot.delete_message(
                        chat_id=callback.message.chat.id,
                        message_id=select_msg_id
                    )
                except:
                    pass
            await state.update_data(model_select_message_id=None)
        except:
            pass

        try:
            for i in range(6):
                try:
                    await callback.message.bot.delete_message(
                        chat_id=callback.message.chat.id,
                        message_id=callback.message.message_id - i - 1
                    )
                except:
                    pass
        except:
            pass

        await callback.message.answer(
            text=(
                f"✅ <b>Настройки сохранены.</b>\n\n"
                f"<b>{task_name}</b>\n\n"
                f"Текущая модель: {model_name}"
            )
        )
        await callback.answer()

    # ==========================================================
    # 15. ОБРАБОТЧИК ВВОДА ПОЛЬЗОВАТЕЛЯ
    # ==========================================================
    @router.message(StateFilter(Form.waiting_for_input))
    async def handle_user_input(message: types.Message, state: FSMContext):
        """Обработка входящих сообщений от пользователя."""
        user_id = message.from_user.id
        username = message.from_user.username or "-"
        text = (message.text or "").strip()
        
        # Проверяем, не в состоянии ли поддержки (сообщения обрабатываются отдельным обработчиком)
        current_state = await state.get_state()
        if current_state == Form.waiting_for_support_message:
            logger.info(f"[handle_user_input] Пользователь {user_id} в состоянии поддержки, пропускаем")
            return

        logger.info(f"[handle_user_input] Пользователь {user_id} отправил: {text[:50]}...")

        await save_message(
            owner_telegram_id=BOT_ID,
            from_id=user_id,
            from_username=message.from_user.username,
            to_id=BOT_ID,
            to_username=None,
            direction="from_client",
            text=text,
            bot_id=BOT_ID
        )

        state_data = await state.get_data()
        task_type = state_data.get("current_task")
        logger.info(f"[handle_user_input] task_type = {task_type}")

        if not task_type:
            logger.warning(f"[handle_user_input] Задача не выбрана для пользователя {user_id}")
            await send_and_log(
                user_id=user_id,
                username=username,
                text="❓ Я не понял ваш запрос.\n\nПожалуйста, выберите действие из меню или начните с команды /start"
            )
            return

        # Проверяем лимит
        can_proceed, limit_message = await check_limit(user_id)
        if not can_proceed:
            await send_and_log(
                user_id=user_id,
                username=username,
                text=limit_message
            )
            return

        prompt_files = {
            "audit_full": "audit_full",
            "audit_positioning": "audit_positioning",
            "funnel": "funnel",
            "creative": "creative_ideas",
            "image": "image",
            "video": "video"
        }

        prompt_file = prompt_files.get(task_type)
        if not prompt_file:
            await send_and_log(
                user_id=user_id,
                username=username,
                text=f"🚧 Неизвестный тип задачи: {task_type}"
            )
            return

        task_names = {
            "audit_full": "Полный аудит сайта",
            "audit_positioning": "Анализ позиционирования",
            "funnel": "Построение воронки",
            "creative": "Создание креативов",
            "image": "Генерация идей для изображения",
            "video": "Генерация рекламного видео"
        }
        task_name = task_names.get(task_type, "Задача")
        logger.info(f"[handle_user_input] Начинаем обработку: {task_name}")

        await send_and_log(
            user_id=user_id,
            username=username,
            text=f"✅ <b>{task_name}</b> — принято в работу.\n\n⏳ Подождите немного, идет анализ..."
        )
        logger.info(f"[handle_user_input] Уведомление отправлено пользователю {user_id}")

        try:
            if task_type == "image":
                selected_model = await models.get_global_model_choice("image")
            elif task_type == "video":
                selected_model = await models.get_global_model_choice("video")
            elif task_type == "audit_positioning":
                selected_model = await models.get_global_model_choice("positioning")
            elif task_type == "creative":
                selected_model = await models.get_global_model_choice("creative")
            else:
                selected_model = await models.get_global_model_choice("audit")

            if task_type == "audit_full":
                logger.info(f"[handle_user_input] Парсинг сайта: {text}")
                website_content = await models.fetch_website_content(text)

                if website_content.startswith("🚧"):
                    await send_and_log(
                        user_id=user_id,
                        username=username,
                        text=f"❌ {website_content}\n\nПопробуйте проверить URL и отправить снова."
                    )
                    await state.update_data(current_task=None)
                    return

                logger.info(f"[handle_user_input] Получено {len(website_content)} символов контента")

            elif task_type == "audit_positioning":
                logger.info(f"[handle_user_input] Анализ позиционирования для: {text}")

                company_name = text
                if "://" in text:
                    from urllib.parse import urlparse
                    try:
                        parsed = urlparse(text)
                        company_name = parsed.netloc.replace("www.", "")
                    except:
                        pass

                logger.info(f"[handle_user_input] Компания для анализа: {company_name}")
                logger.info(f"[handle_user_input] Выполняем поиск через Serper API...")

                search_data = await models.search_company_for_positioning(company_name)
                search_results = search_data[0]
                search_source = search_data[1]
                logger.info(f"[handle_user_input] Получено {len(search_results)} символов результатов поиска")
                logger.info(f"[handle_user_input] Источник поиска: {search_source}")
                logger.info(f"[handle_user_input] Модель для позиционирования: {selected_model}")

            elif task_type == "funnel":
                logger.info(f"[handle_user_input] Анализ воронки для ниши: {text}")

                niche = text.strip()
                logger.info(f"[handle_user_input] Ниша для анализа: {niche}")
                logger.info(f"[handle_user_input] Выполняем поиск ТОП-10 сайтов...")

                search_data = await models.search_funnel_for_niche(niche)
                search_results = search_data[0]
                search_source = search_data[1]
                logger.info(f"[handle_user_input] Получено {len(search_results)} символов результатов поиска")
                logger.info(f"[handle_user_input] Источник поиска: {search_source}")
                logger.info(f"[handle_user_input] Модель для воронки: {selected_model}")

            system_prompt = await models.get_prompt(prompt_file)

            if task_type == "audit_full":
                full_prompt = system_prompt.replace("{url}", text)
                full_prompt = full_prompt.replace("{content}", website_content)
            elif task_type == "audit_positioning":
                full_prompt = system_prompt.replace("{company}", company_name)
                full_prompt = full_prompt.replace("{search_results}", search_results)
            elif task_type == "funnel":
                full_prompt = system_prompt.replace("{niche}", niche)
                full_prompt = full_prompt.replace("{search_results}", search_results)
            else:
                full_prompt = f"{system_prompt}\n\n=== ЗАПРОС ПОЛЬЗОВАТЕЛЯ ===\n{text}"

            if task_type == "image":
                logger.info(f"[handle_user_input] Генерация изображения для запроса: {text[:50]}...")
                
                # Этап 1: Генерируем детальный промпт для изображения
                logger.info(f"[handle_user_input] Этап 1: генерация промпта для изображения")
                image_prompt_result = await models.generate_image_prompt(text)
                
                if isinstance(image_prompt_result, tuple):
                    image_prompt, aspect_ratio = image_prompt_result
                else:
                    logger.error(f"[handle_user_input] generate_image_prompt вернул не tuple: {image_prompt_result}")
                    image_prompt = text  # Используем оригинальный запрос как промпт
                    aspect_ratio = "1024x1024"
                
                if image_prompt.startswith("ERROR"):
                    await send_and_log(
                        user_id=user_id,
                        username=username,
                        text=f"❌ Ошибка генерации промпта: {image_prompt}"
                    )
                    await state.update_data(current_task=None)
                    return
                
                logger.info(f"[handle_user_input] Промпт готов ({len(image_prompt)} символов), соотношение сторон: {aspect_ratio}")
                
                # Этап 2: Генерируем изображение
                logger.info(f"[handle_user_input] Этап 2: вызов модели изображений {selected_model}...")
                
                # Конвертируем aspect_ratio в size для call_image_model
                size_map = {
                    "1:1": "1024x1024",
                    "16:9": "1280x720", 
                    "9:16": "720x1280"
                }
                image_size = size_map.get(aspect_ratio, "1024x1024")
                
                image_result = await models.call_image_model(
                    prompt=image_prompt,
                    model_id=selected_model,
                    size=image_size
                )
                
                logger.info(f"[handle_user_input] call_image_model вернул: {image_result[:100] if image_result else 'None'}...")
                
                if image_result.startswith("ERROR"):
                    await send_and_log(
                        user_id=user_id,
                        username=username,
                        text=f"❌ Ошибка генерации изображения:\n{image_result}"
                    )
                    await state.update_data(current_task=None)
                    return
                
                if image_result.startswith("IMAGE_BASE64:"):
                    # Декодируем base64 и отправляем фото
                    import base64
                    from aiogram.types import FSInputFile
                    import os
                    
                    b64_data = image_result.replace("IMAGE_BASE64:", "")
                    image_bytes = base64.b64decode(b64_data)
                    
                    # Сохраняем во временный файл
                    temp_path = f"/tmp/image_{user_id}_{int(asyncio.get_event_loop().time())}.png"
                    try:
                        with open(temp_path, "wb") as f:
                            f.write(image_bytes)
                        
                        # Показываем пользователю сгенерированный промпт
                        prompt_preview = image_prompt[:200] + "..." if len(image_prompt) > 200 else image_prompt
                        await send_and_log(
                            user_id=user_id,
                            username=username,
                            text=f"🎨 <b>Изображение сгенерировано!</b>\n\n<i>Промпт:</i>\n{prompt_preview}"
                        )
                        
                        # Отправляем фото
                        photo = FSInputFile(temp_path)
                        await send_and_log(
                            user_id=user_id,
                            username=username,
                            text="🖼️ Ваше изображение:",
                            photo=photo
                        )
                        
                        # Кнопки для следующих действий
                        kb = InlineKeyboardBuilder()
                        kb.row(InlineKeyboardButton(text="🔄 Сгенерировать ещё", callback_data="image"))
                        kb.row(InlineKeyboardButton(text="🎨 С другим промптом", callback_data="image_new"))
                        await send_and_log(
                            user_id=user_id,
                            username=username,
                            text="✨ Хотите сгенерировать ещё одно изображение или изменить промпт?",
                            reply_markup=kb.as_markup()
                        )
                        
                        logger.info(f"[handle_user_input] Изображение отправлено пользователю {user_id}")
                        
                    finally:
                        # Удаляем временный файл
                        try:
                            os.remove(temp_path)
                        except:
                            pass
                    
                    # Логируем запрос (генерация изображения = 2 запроса)
                    await log_request(user_id, "image")
                    await log_request(user_id, "image")
                    
                    await state.update_data(current_task=None)
                    return
                else:
                    # Если вернулся не IMAGE_BASE64, показываем как текст (fallback)
                    logger.warning(f"[handle_user_input] Неожиданный формат ответа: {image_result[:100]}")
                    result = f"🎨 <b>Результат генерации:</b>\n\n{image_result}"
            elif task_type == "video":
                logger.info(f"[handle_user_input] Вызов видео-модели {selected_model}...")
                result = await models.call_video_model(
                    prompt=text,
                    model_id=selected_model
                )
                logger.info(f"[handle_user_input] Видео-модель вернула результат")
            elif task_type == "creative":
                state_data = await state.get_data()
                waiting_for_creative_idea = state_data.get("waiting_for_creative_idea", False)

                if waiting_for_creative_idea:
                    # Этап 2: пользователь выбрал идею → генерируем тексты
                    logger.info(f"[handle_user_input] Этап 2: генерация текстов по выбранной идее")

                    original_request = state_data.get("creative_request", "")
                    selected_idea = text

                    text_prompt = await models.get_prompt("creative")
                    full_prompt = f"{text_prompt}\n\n=== ЗАПРОС ПОЛЬЗОВАТЕЛЯ ===\n{original_request}\n\n=== ВЫБРАННАЯ ИДЕЯ ===\n{selected_idea}"

                    result = await models.call_text_model(
                        prompt=full_prompt,
                        model_id=selected_model,
                        task_type="creative"
                    )
                    logger.info(f"[handle_user_input] Тексты сгенерированы: {len(result)} символов")

                    await state.update_data(waiting_for_creative_idea=False)

                    # Разбиваем длинный результат на части (лимит Telegram: 4096 символов)
                    MAX_MESSAGE_LENGTH = 3800
                    header = "📝 <b>Рекламные тексты по выбранной идее:</b>\n\n"

                    if len(header) + len(result) <= MAX_MESSAGE_LENGTH:
                        await send_and_log(
                            user_id=user_id,
                            username=username,
                            text=header + result
                        )
                    else:
                        # Разбиваем на части
                        chunks = []
                        current_chunk = ""
                        lines = result.split('\n')
                        for line in lines:
                            if len(current_chunk) + len(line) + 1 <= MAX_MESSAGE_LENGTH:
                                current_chunk += line + '\n'
                            else:
                                if current_chunk:
                                    chunks.append(current_chunk.strip())
                                current_chunk = line + '\n'
                        if current_chunk:
                            chunks.append(current_chunk.strip())

                        for i, chunk in enumerate(chunks, 1):
                            part_header = f"[{i}/{len(chunks)}] " if len(chunks) > 1 else ""
                            await send_and_log(
                                user_id=user_id,
                                username=username,
                                text=header + part_header + chunk
                            )
                            await asyncio.sleep(0.5)

                    kb = InlineKeyboardBuilder()
                    kb.row(InlineKeyboardButton(text="🎨 Создать рекламный креатив", callback_data="creative_make_image"))
                    kb.row(InlineKeyboardButton(text="🔄 Сгенерировать новые идеи", callback_data="creative_regenerate"))
                    await send_and_log(
                        user_id=user_id,
                        username=username,
                        text="✨ Готово! Хотите создать визуальный креатив для этой идеи?",
                        reply_markup=kb.as_markup()
                    )

                    # Логируем запрос (Этап 2: тексты по выбранной идее)
                    await log_request(user_id, "creative")
                    return

                else:
                    # Этап 1: новый запрос → генерируем 5 идей
                    logger.info(f"[handle_user_input] Этап 1: генерация 5 идей")

                    await state.update_data(
                        creative_request=text,
                        waiting_for_creative_idea=True
                    )

                    logger.info(f"[handle_user_input] Модель генерирует 5 идей...")
                    ideas_result = await models.call_text_model(
                        prompt=full_prompt,
                        model_id=selected_model,
                        task_type="creative"
                    )
                    logger.info(f"[handle_user_input] Идеи получены: {len(ideas_result)} символов")

                    # ОТПРАВЛЯЕМ ИДЕИ ЧЕРЕЗ MARKDOWNV2 (triple backticks работают!)
                    await send_ideas_markdown(user_id, username, ideas_result)

                    kb = InlineKeyboardBuilder()
                    kb.row(InlineKeyboardButton(text="🔄 Сгенерировать новые идеи", callback_data="creative_regenerate"))
                    await send_and_log(
                        user_id=user_id,
                        username=username,
                        text=(
                            "✨ <b>Отлично! 5 креативных концепций готовы.</b>\n\n"
                            "Каждая идея — готовое направление для вашей рекламной кампании.\n\n"
                            "👉 <b>ЧТО ДАЛЬШЕ:</b>\n"
                            "Выберите понравившуюся концепцию, скопируйте её и отправьте мне.\n"
                            "Я сразу подготовлю полный пакет рекламных текстов: заголовки, объявления под разные форматы и рекомендации по визуалу.\n\n"
                            "<b>Если ни одна идея не подошла</b>, нажмите кнопку ниже для генерации новых 5 концепций.\n"
                            "Жду вашего выбора в чате 👇"
                        ),
                        reply_markup=kb.as_markup()
                    )

                    # Логируем запрос (Этап 1: генерация идей)
                    await log_request(user_id, "creative")
                    return
            else:
                logger.info(f"[handle_user_input] Вызов модели {selected_model} для {task_type}...")
                result = await models.call_text_model(
                    prompt=full_prompt,
                    model_id=selected_model,
                    task_type="audit"
                )
                logger.info(f"[handle_user_input] Модель вернула ответ: {len(result)} символов")

            MAX_MESSAGE_LENGTH = 3800
            result_header = f"📊 <b>{task_name}</b> — результат:\n\n"

            if len(result_header) + len(result) <= MAX_MESSAGE_LENGTH:
                await send_and_log(
                    user_id=user_id,
                    username=username,
                    text=result_header + result
                )
                await save_message(
                    owner_telegram_id=BOT_ID,
                    from_id=BOT_ID,
                    from_username=None,
                    to_id=user_id,
                    to_username=username,
                    direction="to_client",
                    text=f"[Результат {task_type}]",
                    bot_id=BOT_ID
                )
            else:
                chunks = []
                current_chunk = ""

                lines = result.split('\n')
                for line in lines:
                    if len(current_chunk) + len(line) + 1 <= MAX_MESSAGE_LENGTH:
                        current_chunk += line + '\n'
                    else:
                        if current_chunk:
                            chunks.append(current_chunk.strip())
                        current_chunk = line + '\n'

                if current_chunk:
                    chunks.append(current_chunk.strip())

                for i, chunk in enumerate(chunks, 1):
                    part_header = f"[{i}/{len(chunks)}] " if len(chunks) > 1 else ""
                    await send_and_log(
                        user_id=user_id,
                        username=username,
                        text=result_header + part_header + chunk
                    )
                    await asyncio.sleep(0.5)

                await save_message(
                    owner_telegram_id=BOT_ID,
                    from_id=BOT_ID,
                    from_username=None,
                    to_id=user_id,
                    to_username=username,
                    direction="to_client",
                    text=f"[Результат {task_type}] ({len(chunks)} частей)",
                    bot_id=BOT_ID
                )

            # Логируем успешный запрос
            if task_type in TASK_TYPE_NAMES:
                await log_request(user_id, task_type)

        except Exception as e:
            logger.error(f"Ошибка при обработке запроса {task_type}: {e}")
            await send_and_log(
                user_id=user_id,
                username=username,
                text=f"❌ Произошла ошибка при обработке запроса.\n\nПопробуйте еще раз или обратитесь к администратору."
            )

        await state.update_data(current_task=None)

    await dp.start_polling(bot)


if __name__ == '__main__':
    asyncio.run(main())


# ==========================================================
# 16. ОБРАБОТКА ОШИБОК
# ==========================================================
from aiogram.types import ErrorEvent

@dp.errors()
async def error_handler(event: ErrorEvent):
    logger.error(f"Ошибка в боте: {event.exception}")
    try:
        await bot.send_message(
            NOTIFY_CHAT_ID,
            f"❗️Ошибка в Ai_Growth_bot:\n{event.exception}"
        )
    except Exception as send_error:
        logger.error(f"Ошибка при отправке уведомления: {send_error}")
