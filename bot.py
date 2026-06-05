```python
import os
import asyncio
import sqlite3
import logging

from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton
)

# =====================================
# ЛОГИ
# =====================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

# =====================================
# ПЕРЕМЕННЫЕ ОКРУЖЕНИЯ RAILWAY
# =====================================

BOT_TOKEN = os.getenv("BOT_TOKEN")

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не найден в Railway Variables")

CHAT_ID = -1002360529455

THREAD_ID_A = 3
THREAD_ID_B = 5

FLOWER_ADMIN_ID = 6792310907
DELIVERY_ADMIN_ID = 542345855

SERVICE_CHAT_ID = 542345855

ALLOWED_RATERS = {
    FLOWER_ADMIN_ID,
    DELIVERY_ADMIN_ID
}

COOLDOWN_HOURS = 20

# =====================================
# БАЗА
# =====================================

conn = sqlite3.connect(
    "ratings.db",
    check_same_thread=False
)

cursor = conn.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS drivers(
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    rating REAL DEFAULT 5.0,
    rating_count INTEGER DEFAULT 0,
    last_request TEXT
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS ratings(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    driver_id INTEGER,
    rater_id INTEGER,
    score INTEGER,
    created_at TEXT
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS requests(
    request_id TEXT,
    driver_id INTEGER,
    rated_by INTEGER,
    UNIQUE(request_id, rated_by)
)
""")

conn.commit()

# =====================================
# BOT
# =====================================

bot = Bot(BOT_TOKEN)
dp = Dispatcher()

# =====================================
# ФУНКЦИИ
# =====================================

def create_driver(driver_id, username):

    cursor.execute(
        """
        INSERT OR IGNORE INTO drivers
        (user_id, username)
        VALUES (?, ?)
        """,
        (driver_id, username)
    )

    conn.commit()


def can_create_request(driver_id):

    cursor.execute(
        """
        SELECT last_request
        FROM drivers
        WHERE user_id=?
        """,
        (driver_id,)
    )

    row = cursor.fetchone()

    if not row:
        return True

    if not row[0]:
        return True

    last_request = datetime.fromisoformat(
        row[0]
    )

    return (
        datetime.utcnow() - last_request
    ) > timedelta(hours=COOLDOWN_HOURS)


def update_last_request(driver_id):

    cursor.execute(
        """
        UPDATE drivers
        SET last_request=?
        WHERE user_id=?
        """,
        (
            datetime.utcnow().isoformat(),
            driver_id
        )
    )

    conn.commit()


def get_rating(driver_id):

    cursor.execute(
        """
        SELECT rating, rating_count
        FROM drivers
        WHERE user_id=?
        """,
        (driver_id,)
    )

    row = cursor.fetchone()

    if row:
        return row

    return 5.0, 0


def add_rating(driver_id, score):

    rating, count = get_rating(driver_id)

    new_rating = (
        rating * count + score
    ) / (count + 1)

    cursor.execute(
        """
        UPDATE drivers
        SET rating=?,
            rating_count=?
        WHERE user_id=?
        """,
        (
            new_rating,
            count + 1,
            driver_id
        )
    )

    conn.commit()

    return round(new_rating, 2)


# =====================================
# DEBUG THREADS
# =====================================

@dp.message()
async def debug_threads(message: Message):

    logging.info(
        f"THREAD={message.message_thread_id} "
        f"CHAT={message.chat.id} "
        f"TEXT={message.text}"
    )


# =====================================
# "+"
# =====================================

@dp.message(F.chat.id == CHAT_ID)
async def plus_handler(message: Message):

    if message.message_thread_id != THREAD_ID_A:
        return

    if (message.text or "").strip() != "+":
        return

    driver_id = message.from_user.id

    username = (
        message.from_user.username
        or str(driver_id)
    )

    create_driver(
        driver_id,
        username
    )

    if not can_create_request(driver_id):
        return

    update_last_request(driver_id)

    rating, _ = get_rating(driver_id)

    request_id = (
        f"{driver_id}_{int(datetime.utcnow().timestamp())}"
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=str(score),
                    callback_data=(
                        f"rate:{driver_id}:"
                        f"{score}:{request_id}"
                    )
                )
            ]
            for score in range(1, 6)
        ]
    )

    await bot.send_message(
        chat_id=CHAT_ID,
        message_thread_id=THREAD_ID_B,
        text=(
            f"Работу @{username} можно оценить\n\n"
            f"Текущий рейтинг водителя: "
            f"{rating:.2f}\n\n"
            f"Выберите оценку:"
        ),
        reply_markup=keyboard
    )


# =====================================
# ОЦЕНКИ
# =====================================

@dp.callback_query(
    F.data.startswith("rate:")
)
async def rate(callback: CallbackQuery):

    if callback.from_user.id not in ALLOWED_RATERS:

        await callback.answer(
            "Нет прав",
            show_alert=True
        )

        return

    _, driver_id, score, request_id = (
        callback.data.split(":")
    )

    driver_id = int(driver_id)
    score = int(score)

    cursor.execute(
        """
        SELECT 1
        FROM requests
        WHERE request_id=?
        AND rated_by=?
        """,
        (
            request_id,
            callback.from_user.id
        )
    )

    if cursor.fetchone():

        await callback.answer(
            "Вы уже оценивали",
            show_alert=True
        )

        return

    cursor.execute(
        """
        INSERT INTO requests
        (
            request_id,
            driver_id,
            rated_by
        )
        VALUES (?, ?, ?)
        """,
        (
            request_id,
            driver_id,
            callback.from_user.id
        )
    )

    cursor.execute(
        """
        INSERT INTO ratings
        (
            driver_id,
            rater_id,
            score,
            created_at
        )
        VALUES (?, ?, ?, ?)
        """,
        (
            driver_id,
            callback.from_user.id,
            score,
            datetime.utcnow().isoformat()
        )
    )

    conn.commit()

    new_rating = add_rating(
        driver_id,
        score
    )

    await bot.send_message(
        SERVICE_CHAT_ID,
        (
            f"⭐ Новая оценка\n\n"
            f"Водитель ID: {driver_id}\n"
            f"Оценка: {score}\n"
            f"Новый рейтинг: {new_rating}"
        )
    )

    await callback.answer(
        f"Оценка {score} сохранена",
        show_alert=True
    )

# =====================================
# СТАРТ
# =====================================

async def main():

    logging.info("BOT STARTED")

    await bot.delete_webhook(
        drop_pending_updates=True
    )

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
```
