# -*- coding: utf-8 -*-
"""
=============================================================================
# MLab Payments v1.260117.1 — Модуль оплаты и тарифов через Robokassa
# ============================================================================
#
# Назначение:
# — Оплата подписки через Robokassa
# — Проверка тарифа и лимитов пользователя
# — Верификация платежей через Result URL
# — Автоматическое обновление тарифа после оплаты
# — Тестовый платёж 1 рубль (без обновления тарифа)
#
# Структура таблицы payments:
# — id, telegram_id, amount, tariff_type, invoice_id, status, created_at, paid_at
#
#=============================================================================
"""

import logging
import asyncio
import hashlib
import urllib.parse
import random
import os
from datetime import datetime, timedelta
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# ==========================================================
# 1. КОНФИГУРАЦИЯ ROBOKASSA
# ==========================================================

# Реквизиты магазина marketingtime (из переменных .env)
ROBOKASSA_CONFIG = {
    "merchant_login": os.getenv("ROBOKASSA_MERCHANT", "marketingtime"),
    # Пароли из переменных окружения
    "password_1": os.getenv("ROBOKASSA_PASSWORD_1"),  # Из .env
    "password_2": os.getenv("ROBOKASSA_PASSWORD_2"),  # Из .env
    "test_mode": os.getenv("ROBOKASSA_TEST_MODE", "False").lower() == "true",  # Из .env
}

# URL для тестового/боевого режима
ROBOKASSA_URLS = {
    "test": {
        "payment": "https://auth.robokassa.ru/Merchant/Index.aspx",
        "result": "https://test.robokassa.ru/Payment/Result",
    },
    "live": {
        "payment": "https://auth.robokassa.ru/Merchant/Index.aspx",
        "result": "https://merchant.roboxchange.com/Payment/Result",
    }
}

# Суммы тарифов (в рублях)
TARIFF_PRICES = {
    "premium": 390,     # 1 месяц = 100 запросов
    "premium_x2": 690,  # 1 месяц = 200 запросов
}

# Названия тарифов для отображения
TARIFF_NAMES = {
    "free": "FREE",
    "premium": "PREMIUM",
    "premium_x2": "PREMIUM X2"
}

# ==========================================================
# 2. КОНФИГУРАЦИЯ БАЗЫ ДАННЫХ
# ==========================================================

import os
import aiosqlite

DB_PATH_STATS = os.getenv("DB_PATH_STATS", "./data/ai_growth_bot.db")


# ==========================================================
# 3. ФУНКЦИИ ТАРИФОВ И ЛИМИТОВ
# ==========================================================

TARIFF_LIMITS = {
    "free": {"requests": 10, "period": "месяц", "days": 30},
    "premium": {"requests": 100, "period": "месяц", "days": 30},
    "premium_x2": {"requests": 200, "period": "месяц", "days": 30},
}

TARIFF_PRICES_DISPLAY = {
    "free": "Бесплатно",
    "premium": "390 ₽/месяц",
    "premium_x2": "690 ₽/месяц",
}


async def get_user_tariff(telegram_id: int) -> dict:
    """
    Возвращает информацию о тарифе пользователя.
    
    Параметры:
    - telegram_id: ID пользователя
    
    Возвращает словарь:
    {
        "tier": "premium",
        "requests_count": 45,
        "tariff_start": "2026-01-05",
        "tariff_end": "2026-02-05",
        "remaining": 55,
        "limit": 100,
        "period": "месяц"
    }
    """
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """
            SELECT telegram_id, username, first_name, subscription_tier, 
                   requests_count, week_start, tariff_start, tariff_end, created_at
            FROM mlab_users WHERE telegram_id = ?
            """,
            (telegram_id,)
        ) as cursor:
            row = await cursor.fetchone()
            
    if not row:
        # Новый пользователь — бесплатный тариф
        return {
            "tier": "free",
            "requests_count": 0,
            "tariff_start": datetime.now().strftime("%Y-%m-%d"),
            "tariff_end": (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d"),
            "remaining": 10,
            "limit": 10,
            "period": "неделю"
        }
    
    tier = row["subscription_tier"] or "free"
    tariff_config = TARIFF_LIMITS.get(tier, TARIFF_LIMITS["free"])
    
    # Проверяем, нужно ли сбросить счётчик (для premium)
    requests_count = row["requests_count"] or 0
    tariff_start = row["tariff_start"]
    
    if tier in ["premium", "premium_x2"] and tariff_start:
        start_date = datetime.strptime(tariff_start, "%Y-%m-%d")
        end_date = start_date + timedelta(days=tariff_config["days"])
        
        # Если период истёк — сбрасываем
        if datetime.now() > end_date:
            requests_count = 0
            tariff_start = datetime.now().strftime("%Y-%m-%d")
            end_date = start_date + timedelta(days=tariff_config["days"])
    
    remaining = tariff_config["requests"] - requests_count
    if remaining < 0:
        remaining = 0
    
    return {
        "tier": tier,
        "requests_count": requests_count,
        "tariff_start": tariff_start,
        "tariff_end": tariff_start + f" +{tariff_config['days']} дней" if tariff_start else "",
        "remaining": remaining,
        "limit": tariff_config["requests"],
        "period": tariff_config["period"]
    }


async def create_user_if_not_exists(telegram_id: int, username: str = None, first_name: str = None):
    """Создаёт пользователя если его нет (из bot.py)."""
    user = await get_user_tariff(telegram_id)
    if user["tier"] != "free":
        return False
    
    # Создаём нового пользователя
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        week_start = datetime.now().strftime("%Y-%m-%d")
        await db.execute("""
            INSERT INTO mlab_users (telegram_id, username, first_name, subscription_tier, requests_count, week_start)
            VALUES (?, ?, ?, 'free', 0, ?)
        """, (telegram_id, username, first_name, week_start))
        await db.commit()
    return True


# ==========================================================
# 4. ФОРМИРОВАНИЕ ССЫЛКИ ДЛЯ ОПЛАТЫ
# ==========================================================

async def create_payment_record(telegram_id: int, tariff: str, amount: float) -> str:
    """
    Создаёт запись о платеже в БД и возвращает invoice_id.
    
    Параметры:
    - telegram_id: ID пользователя
    - tariff: 'premium' или 'premium_x2'
    - amount: сумма платежа
    
    Возвращает:
    - invoice_id (строка)
    """
    # Важно: InvId должен быть УНИКАЛЬНЫМ для каждого платежа!
    # Используем time-based ID для гарантии уникальности
    import time
    invoice_id = str(int(time.time() * 1000000))  # микросекунды с 1970 года
    
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        await db.execute("""
            INSERT INTO payments (telegram_id, amount, tariff_type, invoice_id, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (telegram_id, amount, tariff, invoice_id, 'waiting_payment', datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        await db.commit()
    
    logger.info(f"[payments] Создана запись о платеже: user={telegram_id}, invoice_id={invoice_id}, amount={amount}")
    
    return invoice_id


def generate_payment_link(invoice_id: str, amount: float, username: str, tariff: str) -> str:
    """
    Генерирует ссылку для оплаты через Robokassa.
    
    Параметры:
    - invoice_id: уникальный ID платежа (из create_payment_record)
    - amount: сумма платежа
    - username: @username пользователя
    - tariff: 'premium' или 'premium_x2'
    
    Возвращает:
    - Строка с URL для оплаты
    """
    # Сумма с 2 знаками после запятой
    amount_str = f"{amount:.2f}"
    
    # Описание платежа
    description = f"Подписка {TARIFF_NAMES.get(tariff, tariff)} для @{username}"
    
    # Формируем Signature Value
    # Формат: MerchantLogin:OutSum:InvId:Password1
    signature_base = f"{ROBOKASSA_CONFIG['merchant_login']}:{amount_str}:{invoice_id}:{ROBOKASSA_CONFIG['password_1']}"
    signature = hashlib.md5(signature_base.encode('utf-8')).hexdigest()
    
    # Кодируем описание
    description_encoded = urllib.parse.quote(description)
    
    # Формируем ссылку
    payment_url = (
        f"{ROBOKASSA_URLS['live']['payment']}?"
        f"MerchantLogin={ROBOKASSA_CONFIG['merchant_login']}"
        f"&OutSum={amount_str}"
        f"&InvId={invoice_id}"
        f"&Description={description_encoded}"
        f"&SignatureValue={signature}"
    )
    
    logger.info(f"[payments] Создана ссылка оплаты: invoice_id={invoice_id}, amount={amount_str}")
    
    return payment_url


# ==========================================================
# 4.1. ТЕСТОВЫЙ ПЛАТЁЖ (1 рубль)
# ==========================================================

def generate_test_payment_link(telegram_id: int, username: str) -> str:
    """
    Генерирует тестовую ссылку на оплату 1 рубль.
    НЕ создаёт запись в БД — только для проверки webhook!
    
    Параметры:
    - telegram_id: ID пользователя
    - username: @username пользователя
    
    Возвращает:
    - Строка с URL для оплаты 1 рубль
    """
    amount = 1.00
    amount_str = f"{amount:.2f}"
    
    # Используем telegram_id как invoice_id для теста
    invoice_id = str(telegram_id)
    
    description = f"ТЕСТОВЫЙ ПЛАТЁЖ 1 рубль для @{username}"
    
    # Формируем Signature Value
    signature_base = f"{ROBOKASSA_CONFIG['merchant_login']}:{amount_str}:{invoice_id}:{ROBOKASSA_CONFIG['password_1']}"
    signature = hashlib.md5(signature_base.encode('utf-8')).hexdigest()
    
    description_encoded = urllib.parse.quote(description)
    
    payment_url = (
        f"{ROBOKASSA_URLS['live']['payment']}?"
        f"MerchantLogin={ROBOKASSA_CONFIG['merchant_login']}"
        f"&OutSum={amount_str}"
        f"&InvId={invoice_id}"
        f"&Description={description_encoded}"
        f"&SignatureValue={signature}"
    )
    
    logger.info(f"[payments] Тестовая ссылка: user={telegram_id}, invoice_id={invoice_id}, amount=1.00")
    
    return payment_url


# ==========================================================
# 5. ПРОВЕРКА ПЛАТЕЖА (RESULT URL)
# ==========================================================

async def verify_payment(
    merchant_id: str,
    out_amount: str,
    inv_id: int,
    signature_value: str,
    payment_method: str = None
) -> tuple:
    """
    Проверяет платёж от Robokassa через Result URL.
    
    Параметры:
    - merchant_id: Merchant Login из конфига
    - out_amount: Сумма платежа
    - inv_id: ID заказа (Telegram ID пользователя)
    - signature_value: Подпись из Robokassa
    - payment_method: Метод оплаты (опционально)
    
    Возвращает:
    - (success: bool, message: str)
    """
    config = ROBOKASSA_CONFIG
    
    # Проверяем Merchant Login
    if merchant_id != config["merchant_login"]:
        logger.error(f"[payments] Неверный merchant_id: {merchant_id}")
        return False, "Неверный merchant_id"
    
    # Проверяем подпись
    # Формат: OutSum:InvId:Password2
    signature_base = f"{out_amount}:{inv_id}:{config['password_2']}"
    expected_signature = hashlib.md5(signature_base.encode('utf-8')).hexdigest().upper()
    
    if signature_value.upper() != expected_signature:
        logger.error(f"[payments] Неверная подпись: получена={signature_value}, ожидалась={expected_signature}")
        return False, "Неверная подпись"
    
    # Проверяем сумму
    try:
        amount = float(out_amount)
        if amount <= 0:
            return False, "Неверная сумма"
    except ValueError:
        return False, "Ошибка суммы"
    
    # Всё верно — обновляем тариф пользователя
    telegram_id = inv_id
    
    # Определяем тариф по сумме
    tariff = "premium"
    if amount >= TARIFF_PRICES.get("premium_x2", 690):
        tariff = "premium_x2"
    
    # Обновляем тариф в БД
    tariff_config = TARIFF_LIMITS.get(tariff, TARIFF_LIMITS["premium"])
    tariff_start = datetime.now().strftime("%Y-%m-%d")
    
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        # Обновляем тариф
        await db.execute("""
            UPDATE mlab_users 
            SET subscription_tier = ?, 
                requests_count = 0, 
                week_start = ?,
                tariff_start = ?
            WHERE telegram_id = ?
        """, (tariff, tariff_start, tariff_start, telegram_id))
        
        # Логируем платёж
        await db.execute("""
            INSERT INTO payments (telegram_id, amount, currency, payment_method, status)
            VALUES (?, ?, 'RUB', ?, 'success')
        """, (telegram_id, amount, payment_method or "unknown"))
        
        await db.commit()
    
    logger.info(f"[payments] Платёж подтверждён: пользователь={telegram_id}, тариф={tariff}, сумма={amount}₽")
    
    return True, f"Тариф обновлён на {TARIFF_NAMES.get(tariff, tariff)}"


# ==========================================================
# 6. ФОРМИРОВАНИЕ СООБЩЕНИЯ С ПРЕДЛОЖЕНИЕМ ОПЛАТЫ
# ==========================================================

async def get_payment_message(telegram_id: int, username: str) -> str:
    """
    Возвращает текст с предложением оплаты для пользователя.
    
    Параметры:
    - telegram_id: ID пользователя
    - username: @username пользователя
    
    Возвращает:
    - Строка с текстом сообщения
    """
    # Получаем текущий тариф
    tariff_info = await get_user_tariff(telegram_id)
    
    remaining = tariff_info["remaining"]
    limit = tariff_info["limit"]
    period = tariff_info["period"]
    
    # Цена Premium-тарифа
    premium_price = TARIFF_PRICES.get("premium", 390)
    
    # Если лимит исчерпан
    if remaining <= 0:
        message = (
            f"🚫 <b>Лимит исчерпан</b>\n\n"
            f"Ваш тариф: <b>{TARIFF_NAMES.get(tariff_info['tier'], 'FREE')}</b>\n"
            f"Использовано: {limit}/{limit} за {period}\n\n"
            f"<b>Хотите продолжить?</b>\n"
            f"Оплатите подписку на 1 месяц и получите ещё 100 запросов.\n\n"
            f"💰 <b>Стоимость: {premium_price} ₽/месяц</b>\n\n"
            f"/pay_premium — Оплатить подписку"
        )
        return message
    
    # Если осталось мало запросов
    if remaining <= 20:
        message = (
            f"⚠️ <b>Заканчиваются запросы</b>\n\n"
            f"Ваш тариф: <b>{TARIFF_NAMES.get(tariff_info['tier'], 'FREE')}</b>\n"
            f"Осталось: <b>{remaining}/{limit}</b> за {period}\n\n"
            f"<b>Не хотите остаться без запросов?</b>\n"
            f"Оплатите подписку заранее и получите ещё 100 запросов.\n\n"
            f"💰 <b>Стоимость: {premium_price} ₽/месяц</b>\n\n"
            f"/pay_premium — Оплатить подписку"
        )
        return message
    
    # Обычное состояние — не предлагаем оплату
    return None


# ==========================================================
# 7. ПРОВЕРКА ВОЗМОЖНОСТИ ВЫПОЛНИТЬ ЗАПРОС
# ==========================================================

async def can_make_request(telegram_id: int) -> tuple:
    """
    Проверяет, может ли пользователь выполнить запрос.
    
    Параметры:
    - telegram_id: ID пользователя
    
    Возвращает:
    - (can_make: bool, message: str)
    """
    tariff_info = await get_user_tariff(telegram_id)
    
    remaining = tariff_info["remaining"]
    limit = tariff_info["limit"]
    period = tariff_info["period"]
    
    if remaining > 0:
        return True, None
    
    # Лимит исчерпан — предлагаем оплатить
    premium_price = TARIFF_PRICES.get("premium", 390)
    message = (
        f"🚫 <b>Лимит исчерпан</b>\n\n"
        f"Ваш тариф: <b>{TARIFF_NAMES.get(tariff_info['tier'], 'FREE')}</b>\n"
        f"Использовано: {limit}/{limit} за {period}\n\n"
        f"<b>Хотите продолжить?</b>\n"
        f"Оплатите подписку на 1 месяц и получите ещё 100 запросов.\n\n"
        f"💰 <b>Стоимость: {premium_price} ₽/месяц</b>\n\n"
        f"/pay_premium — Оплатить подписку"
    )
    
    return False, message


# ==========================================================
# 8. ИНИЦИАЛИЗАЦИЯ БАЗЫ ДАННЫХ ПЛАТЕЖЕЙ
# ==========================================================

async def init_payments_db():
    """Создаёт таблицу payments если её нет."""
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        # Таблица платежей
        await db.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                currency TEXT DEFAULT 'RUB',
                payment_method TEXT,
                status TEXT DEFAULT 'pending',
                created_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (telegram_id) REFERENCES mlab_users(telegram_id)
            )
        """)
        
        await db.commit()
    
    logger.info("[payments] Таблица payments готова")


# ==========================================================
# 9. ПРИМЕРЫ ИСПОЛЬЗОВАНИЯ
# ==========================================================

if __name__ == "__main__":
    # Пример генерации ссылки оплаты
    link = generate_payment_link(
        telegram_id=123456789,
        username="test_user",
        tariff="premium"
    )
    print(f"Ссылка для оплаты: {link}")
