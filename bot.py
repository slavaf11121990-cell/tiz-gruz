import os
import re
import time
import sqlite3
import json
import traceback
import requests
from datetime import date, datetime, timezone, timedelta
from vk_api import VkApi
from vk_api.utils import get_random_id
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType
from vk_api.keyboard import VkKeyboard, VkKeyboardColor

TOKEN = os.environ.get('VK_TOKEN')
GROUP_ID = int(os.environ.get('GROUP_ID', 244280030))
ADMIN_ID = int(os.environ.get('ADMIN_ID', 572959468))

vk_session = VkApi(token=TOKEN)
vk = vk_session.get_api()

CITY_ALIASES = {
    "мск": "Москва",
    "екб": "Екатеринбург",
    "екат": "Екатеринбург",
    "нск": "Новосибирск",
    "спб": "Санкт-Петербург",
    "питер": "Санкт-Петербург",
    "челяба": "Челябинск",
    "магнитка": "Магнитогорск",
    "кизил": "Кизильское",
    "южно-уральск": "Южноуральск",
    "пыть ях": "Пыть-Ях",
    "пытьях": "Пыть-Ях",
    "юганск": "Нефтеюганск",
    "уренгой": "Новый Уренгой",
    "нур": "Новый Уренгой",
    "тарко сале": "Тарко-Сале",
    "таркосале": "Тарко-Сале",
    "стр": "Стерлитамак",
    "стерлик": "Стерлитамак",
}

MULTI_WORD_CITIES = [
    "Санкт-Петербург", "Нижний Новгород", "Набережные Челны", "Новый Уренгой",
    "Ростов-на-Дону", "Великий Новгород", "Старый Оскол", "Сергиев Посад",
    "Каменск-Уральский", "Нижний Тагил", "Комсомольск-на-Амуре", "Петропавловск-Камчатский",
    "Южно-Сахалинск", "Ханты-Мансийск", "Горно-Алтайск", "Йошкар-Ола",
    "Улан-Удэ", "Нарьян-Мар", "Тарко-Сале", "Пыть-Ях", "Верхняя Пышма",
    "Белая Калитва", "Минеральные Воды", "Красная Поляна", "Орехово-Зуево",
    "Павловский Посад", "Аэропорт Уфа"
]

CITY_TZ = {
    "Калининград": 2,
    "Москва": 3, "Санкт-Петербург": 3, "Казань": 3, "Нижний Новгород": 3,
    "Ростов-на-Дону": 3, "Краснодар": 3, "Сочи": 3, "Воронеж": 3, "Волгоград": 3,
    "Саратов": 4, "Самара": 4, "Тольятти": 4, "Ульяновск": 4, "Ижевск": 4, "Астрахань": 4, "Оренбург": 5,
    "Сибай": 5, "Баймак": 5, "Уфа": 5, "Стерлитамак": 5, "Салават": 5, "Мелеуз": 5, "Белорецк": 5,
    "Магнитогорск": 5, "Челябинск": 5, "Южноуральск": 5, "Екатеринбург": 5, "Верхняя Пышма": 5,
    "Нижний Тагил": 5, "Каменск-Уральский": 5, "Пермь": 5, "Курган": 5,
    "Тюмень": 5, "Тобольск": 5, "Сургут": 5, "Нефтеюганск": 5, "Пыть-Ях": 5, "Ханты-Мансийск": 5,
    "Нижневартовск": 5, "Ноябрьск": 5, "Губкинский": 5, "Пурпе": 5, "Тарко-Сале": 5, "Новый Уренгой": 5, "Коротчаево": 5,
    "Омск": 6,
    "Новосибирск": 7, "Томск": 7, "Кемерово": 7, "Новокузнецк": 7, "Барнаул": 7, "Красноярск": 7, "Абакан": 7, "Кызыл": 7,
    "Иркутск": 8, "Братск": 8, "Улан-Удэ": 8,
    "Чита": 9, "Благовещенск": 9, "Якутск": 9,
    "Хабаровск": 10, "Владивосток": 10, "Комсомольск-на-Амуре": 10,
    "Магадан": 11, "Южно-Сахалинск": 11,
    "Петропавловск-Камчатский": 12, "Анадырь": 12
}

TRANSPORTS = [
    "Легковая до 400 кг",
    "Легковая до 800 кг (фургон)",
    "Грузовая открытая 5–10 т",
    "Грузовая закрытая 5–10 т",
    "Автомобиль свыше 10 т",
    "Длинномер",
]

LOAD_TYPES = [
    "🚛 Вся машина",
    "📦 Попутный догруз",
]

PHONE_RE = re.compile(r'^(\+7|7|8)\d{10}$')


def get_city_tz(city_name):
    if city_name:
        for k, offset in CITY_TZ.items():
            if k.lower() == city_name.strip().lower():
                return timezone(timedelta(hours=offset)), offset
    return timezone(timedelta(hours=2)), 2


def init_db():
    conn = sqlite3.connect("database.db")
    cursor = conn.cursor()
    cursor.execute("CREATE TABLE IF NOT EXISTS drivers (user_id INTEGER PRIMARY KEY, phone TEXT, cities TEXT, transport TEXT)")
    cursor.execute("CREATE TABLE IF NOT EXISTS blacklist (user_id INTEGER PRIMARY KEY)")
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS passengers (
            user_id INTEGER PRIMARY KEY, step TEXT, point_from TEXT, point_to TEXT,
            transport TEXT, load_type TEXT, seats TEXT, weight TEXT, day TEXT, time TEXT, phone TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id INTEGER PRIMARY KEY AUTOINCREMENT, passenger_id INTEGER,
            order_type TEXT, point_from TEXT, point_to TEXT, transport TEXT,
            load_type TEXT, seats TEXT, weight TEXT, day TEXT, time TEXT, phone TEXT,
            status TEXT, driver_id INTEGER
        )
    """)
    conn.commit()
    conn.close()


def migrate_db():
    conn = sqlite3.connect("database.db")
    cursor = conn.cursor()
    migrations = [
        ("drivers", "cities", "TEXT"),
        ("drivers", "transport", "TEXT"),
        ("passengers", "transport", "TEXT"),
        ("passengers", "load_type", "TEXT"),
        ("passengers", "weight", "TEXT"),
        ("orders", "transport", "TEXT"),
        ("orders", "load_type", "TEXT"),
        ("orders", "weight", "TEXT"),
    ]
    for table, col, typ in migrations:
        try:
            cursor.execute("ALTER TABLE {} ADD COLUMN {} {}".format(table, col, typ))
            conn.commit()
        except sqlite3.OperationalError:
            pass
    conn.close()


init_db()
migrate_db()


def main_kb():
    kb = VkKeyboard(one_time=False, inline=True)
    kb.add_button("📦 Отправить груз", color=VkKeyboardColor.PRIMARY)
    kb.add_line()
    kb.add_button("🚗 Я водитель", color=VkKeyboardColor.POSITIVE)
    return kb.get_keyboard()


def cancel_kb():
    kb = VkKeyboard(one_time=False, inline=True)
    kb.add_button("❌ Отмена", color=VkKeyboardColor.NEGATIVE)
    return kb.get_keyboard()


def transport_kb():
    # Ровно 6 строк (лимит ВК для inline-клавиатуры)
    kb = VkKeyboard(one_time=False, inline=True)
    for i, item in enumerate(TRANSPORTS):
        kb.add_button(item, color=VkKeyboardColor.SECONDARY)
        if i < len(TRANSPORTS) - 1:
            kb.add_line()
    kb.add_button("❌ Отмена", color=VkKeyboardColor.NEGATIVE)
    return kb.get_keyboard()


def load_type_kb():
    kb = VkKeyboard(one_time=False, inline=True)
    kb.add_button("🚛 Вся машина", color=VkKeyboardColor.PRIMARY)
    kb.add_line()
    kb.add_button("📦 Попутный догруз", color=VkKeyboardColor.SECONDARY)
    kb.add_line()
    kb.add_button("❌ Отмена", color=VkKeyboardColor.NEGATIVE)
    return kb.get_keyboard()


def date_kb():
    kb = VkKeyboard(one_time=False, inline=True)
    kb.add_button("Сегодня", color=VkKeyboardColor.PRIMARY)
    kb.add_button("Завтра", color=VkKeyboardColor.PRIMARY)
    kb.add_line()
    kb.add_button("❌ Отмена", color=VkKeyboardColor.NEGATIVE)
    return kb.get_keyboard()


def confirm_kb():
    kb = VkKeyboard(one_time=False, inline=True)
    kb.add_button("✅ НОМЕР ВЕРНЫЙ", color=VkKeyboardColor.POSITIVE)
    kb.add_line()
    kb.add_button("❌ Отмена", color=VkKeyboardColor.NEGATIVE)
    return kb.get_keyboard()


def passenger_actions_kb(order_id):
    kb = VkKeyboard(one_time=False, inline=True)
    kb.add_button("❌ Отказаться от отправки", color=VkKeyboardColor.NEGATIVE, payload={"type": "cancel_trip", "order_id": order_id})
    kb.add_line()
    kb.add_button("⚠️ Водитель не позвонил", color=VkKeyboardColor.SECONDARY, payload={"type": "driver_no_call", "order_id": order_id})
    kb.add_line()
    kb.add_button("📩 Пожаловаться", color=VkKeyboardColor.PRIMARY, payload={"type": "complaint", "order_id": order_id})
    return kb.get_keyboard()


def driver_actions_kb(order_id):
    kb = VkKeyboard(one_time=False, inline=True)
    kb.add_button("❌ Отказаться от заказа", color=VkKeyboardColor.NEGATIVE, payload={"type": "driver_cancel", "order_id": order_id})
    kb.add_line()
    kb.add_button("📩 Пожаловаться", color=VkKeyboardColor.PRIMARY, payload={"type": "complaint", "order_id": order_id})
    return kb.get_keyboard()


def take_order_kb(order_id):
    kb = VkKeyboard(one_time=False, inline=True)
    kb.add_button("🎯 ВЗЯТЬ ЗАКАЗ", color=VkKeyboardColor.POSITIVE, payload={"type": "take_order", "order_id": order_id})
    return kb.get_keyboard()


def send_msg(user_id, text, keyboard=None):
    vk.messages.send(user_id=user_id, message=text, random_id=get_random_id(), keyboard=keyboard)


def normalize_city(text):
    t = text.strip().lower()
    if not t or not re.match(r'^[а-яёa-z\s\-]+$', t):
        return None
    if t in CITY_ALIASES:
        return CITY_ALIASES[t]
    words = t.split()
    res = []
    for w in words:
        parts = [p.capitalize() if p not in ["на", "в", "у"] else p for p in w.split("-")]
        res.append("-".join(parts))
    return " ".join(res)


def parse_cities_list(text):
    raw = text.strip()
    found = []
    temp_lower = raw.lower()
    for mc in MULTI_WORD_CITIES:
        mc_low = mc.lower()
        if mc_low in temp_lower:
            found.append(mc)
            temp_lower = temp_lower.replace(mc_low, " ")
    tokens = [tok.strip() for tok in re.split(r'[,;\n\s]+', temp_lower) if tok.strip()]
    for tok in tokens:
        norm = normalize_city(tok)
        if norm and norm not in found:
            found.append(norm)
    return found


def parse_order_date(day_str, tz_obj):
    t = day_str.strip().lower()
    today = datetime.now(tz_obj).date()
    if t == "сегодня":
        return today
    if t == "завтра":
        return today + timedelta(days=1)
    clean = t.replace(" ", ".").replace("-", ".").replace("/", ".")
    match = re.match(r'^(\d{1,2})\.(\d{1,2})\.(\d{2,4})$', clean)
    if not match:
        return None
    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if year < 100:
        year += 2000
    try:
        return date(year, month, day)
    except ValueError:
        return None


def is_valid_date(text, city_from=None):
    tz_obj, _ = get_city_tz(city_from)
    d = parse_order_date(text, tz_obj)
    if d is None:
        return False
    return d >= datetime.now(tz_obj).date()


def parse_order_time(time_str):
    clean = time_str.strip().replace(".", ":").replace(" ", ":").replace("-", ":")
    match = re.match(r'^(\d{1,2}):(\d{2})$', clean)
    if not match:
        return None
    hours, minutes = int(match.group(1)), int(match.group(2))
    if 0 <= hours <= 23 and 0 <= minutes <= 59:
        return hours, minutes
    return None


def is_valid_time(text, day_str=None, city_from=None):
    parsed = parse_order_time(text)
    if parsed is None:
        return False
    if day_str:
        tz_obj, _ = get_city_tz(city_from)
        d = parse_order_date(day_str, tz_obj)
        now = datetime.now(tz_obj)
        if d == now.date():
            h, m = parsed
            if (h, m) < (now.hour, now.minute):
                return False
    return True


def is_order_expired(day_str, time_str, city_from=None):
    tz_obj, _ = get_city_tz(city_from)
    d = parse_order_date(day_str, tz_obj)
    if d is None:
        return True
    now = datetime.now(tz_obj)
    if d < now.date():
        return True
    if d == now.date() and time_str:
        parsed_t = parse_order_time(time_str)
        if parsed_t:
            h, m = parsed_t
            order_dt = datetime(d.year, d.month, d.day, h, m, tzinfo=tz_obj)
            if now > order_dt + timedelta(minutes=30):
                return True
    return False


def clean_phone(text):
    return re.sub(r'[\s\-\(\)]', '', text)


def valid_phone(text):
    return bool(PHONE_RE.match(clean_phone(text)))


def driver_matches(driver_cities, driver_transport, p_from, p_to, p_transport):
    if not driver_cities:
        return False
    cities = [c.strip().lower() for c in driver_cities.split(",") if c.strip()]
    if (p_from.lower() not in cities) and (p_to.lower() not in cities):
        return False
    norm_drv = "Легковая до 800 кг (фургон)" if driver_transport == "Легковая до 800 кг (фургон, пикап)" else driver_transport
    if norm_drv != p_transport:
        return False
    return True


def broadcast_order(cursor, order_id):
    cursor.execute(
        "SELECT passenger_id, order_type, point_from, point_to, transport, load_type, seats, weight, day, time FROM orders WHERE order_id = ?",
        (order_id,)
    )
    o = cursor.fetchone()
    if not o:
        return 0
    p_id, o_type, p_from, p_to, p_transport, p_load_type, p_seats, p_weight, p_day, p_time = o

    if is_order_expired(p_day, p_time, p_from):
        print("Заказ №{} на {} {} просрочен, не рассылаю.".format(order_id, p_day, p_time), flush=True)
        cursor.execute("UPDATE orders SET status='expired' WHERE order_id=?", (order_id,))
        return 0

    _, tz_offset = get_city_tz(p_from)
    load_line = "📋 Формат: {}\n".format(p_load_type) if p_load_type else ""
    order_text = (
        "📦 НОВЫЙ ГРУЗ №{}!\n\n"
        "📍 Откуда: {}\n"
        "🎯 Куда: {}\n"
        "🚗 Машина: {}\n"
        "{}"
        "📦 Груз: {}\n"
        "⚖️ Вес: {}\n"
        "📅 Дата: {}\n"
        "🕐 Время: {} (местное, UTC+{})\n\n"
        "⚠️ Номер телефона будет доступен после нажатия кнопки!"
    ).format(order_id, p_from, p_to, p_transport, load_line, p_seats, p_weight, p_day, p_time, tz_offset)

    sent_count = 0
    cursor.execute("SELECT user_id, cities, transport FROM drivers WHERE user_id NOT IN (SELECT user_id FROM blacklist)")
    for driver_id, driver_cities, driver_transport in cursor.fetchall():
        if driver_id == p_id:
            continue
        if driver_matches(driver_cities, driver_transport, p_from, p_to, p_transport):
            try:
                send_msg(driver_id, order_text, take_order_kb(order_id))
                sent_count += 1
            except Exception as e:
                print("Не удалось отправить заказ водителю {}: {}".format(driver_id, e), flush=True)
    return sent_count


def handle_message(user_id, text, payload):
    conn = sqlite3.connect("database.db")
    cursor = conn.cursor()
    try:
        if user_id == ADMIN_ID and text.lower().startswith("бан "):
            try:
                _, ban_id_str = text.lower().split(maxsplit=1)
                ban_id = int(ban_id_str.strip())
                cursor.execute("INSERT OR IGNORE INTO blacklist (user_id) VALUES (?)", (ban_id,))
                conn.commit()
                send_msg(user_id, "✅ Водитель {} добавлен в чёрный список.".format(ban_id))
            except Exception:
                send_msg(user_id, "❌ Неверный формат. Напишите: бан 123456789")
            return

        if user_id == ADMIN_ID and text.lower().startswith("разбан "):
            try:
                _, unban_id_str = text.lower().split(maxsplit=1)
                unban_id = int(unban_id_str.strip())
                cursor.execute("DELETE FROM blacklist WHERE user_id = ?", (unban_id,))
                conn.commit()
                if cursor.rowcount > 0:
                    send_msg(user_id, "✅ Пользователь {} удалён из чёрного списка.".format(unban_id))
                    try:
                        send_msg(unban_id, "✅ Ваш доступ к сервису восстановлен.")
                    except Exception:
                        pass
                else:
                    send_msg(user_id, "ℹ️ Пользователь {} не найден в чёрном списке.".format(unban_id))
            except Exception:
                send_msg(user_id, "❌ Неверный формат. Напишите: разбан 123456789")
            return

        if user_id == ADMIN_ID and text.lower().strip() == "банлист":
            cursor.execute("SELECT user_id FROM blacklist")
            rows = cursor.fetchall()
            if not rows:
                send_msg(user_id, "📋 Чёрный список пуст.")
            else:
                ids_str = "\n".join(["• {}".format(r[0]) for r in rows])
                send_msg(user_id, "🚫 В чёрном списке:\n{}".format(ids_str))
            return

        if payload:
            ptype = payload.get("type")
            oid = payload.get("order_id")

            if ptype == "take_order":
                cursor.execute(
                    "SELECT passenger_id, order_type, point_from, point_to, phone, status, driver_id, day, time FROM orders WHERE order_id = ?",
                    (oid,)
                )
                o = cursor.fetchone()
                if o:
                    p_id, o_type, p_from, p_to, p_phone, status, cur_drv, p_day, p_time = o

                    if p_id == user_id:
                        send_msg(user_id, "❌ Нельзя взять собственный заказ.")
                        return

                    if is_order_expired(p_day, p_time, p_from):
                        cursor.execute("UPDATE orders SET status='expired' WHERE order_id=?", (oid,))
                        conn.commit()
                        send_msg(user_id, "❌ Заказ №{} уже устарел ({} {}). Он больше не актуален.".format(oid, p_day, p_time), main_kb())
                        return

                    if status == "active":
                        cursor.execute("UPDATE orders SET status='taken', driver_id=? WHERE order_id=?", (user_id, oid))
                        conn.commit()
                        txt_drv = "✅ Вы взяли груз №{}!\n\n📍 {} -> {}\n📱 ТЕЛЕФОН: {}\n\n⚠️ Свяжитесь с отправителем в течение 10 минут!".format(oid, p_from, p_to, p_phone)
                        txt_pass = "🚕 Водитель принял вашу заявку на груз! Ожидайте звонка в течение 10 минут."
                        send_msg(user_id, txt_drv, driver_actions_kb(oid))
                        send_msg(p_id, txt_pass, passenger_actions_kb(oid))
                        send_msg(user_id, "Выберите действие:", main_kb())
                    elif cur_drv == user_id:
                        send_msg(user_id, "Вы уже взяли этот заказ.")
                    else:
                        send_msg(user_id, "❌ Заказ №{} уже забрал другой водитель!".format(oid))
                return

            if ptype == "cancel_trip":
                cursor.execute("SELECT passenger_id, driver_id FROM orders WHERE order_id=?", (oid,))
                o = cursor.fetchone()
                if o:
                    p_id, d_id = o
                    if p_id == user_id:
                        cursor.execute("UPDATE orders SET status='cancelled' WHERE order_id=?", (oid,))
                        conn.commit()
                        send_msg(user_id, "❌ Вы отменили заявку.", main_kb())
                        if d_id:
                            send_msg(d_id, "❌ Отправитель отменил заказ №{}.".format(oid))
                return

            if ptype == "driver_no_call":
                cursor.execute("SELECT passenger_id, driver_id FROM orders WHERE order_id=?", (oid,))
                o = cursor.fetchone()
                if o:
                    p_id, d_id = o
                    if p_id == user_id:
                        cursor.execute("UPDATE orders SET status='active', driver_id=NULL WHERE order_id=?", (oid,))
                        conn.commit()
                        send_msg(user_id, "Заказ возвращён в поиск. Ждите другого водителя.")
                        if d_id:
                            send_msg(d_id, "⚠️ Отправитель сообщил, что вы не позвонили. Заказ №{} возвращён в поиск.".format(oid))
                        broadcast_order(cursor, oid)
                return

            if ptype == "driver_cancel":
                cursor.execute("SELECT passenger_id, driver_id FROM orders WHERE order_id=?", (oid,))
                o = cursor.fetchone()
                if o:
                    p_id, d_id = o
                    if d_id == user_id:
                        cursor.execute("UPDATE orders SET status='active', driver_id=NULL WHERE order_id=?", (oid,))
                        conn.commit()
                        send_msg(user_id, "❌ Вы отказались от заказа.", main_kb())
                        send_msg(p_id, "⚠️ Водитель отказался от заказа. Ищем другого.")
                        broadcast_order(cursor, oid)
                return

            if ptype == "complaint":
                cursor.execute("INSERT OR REPLACE INTO passengers (user_id, step) VALUES (?, 'complaint')", (user_id,))
                conn.commit()
                send_msg(user_id, "📩 Опишите проблему одним сообщением. Мы разберёмся.", keyboard=cancel_kb())
                return

        cursor.execute("SELECT step FROM passengers WHERE user_id = ?", (user_id,))
        res = cursor.fetchone()
        (step,) = res if res else ('main_menu',)
        text_lower = text.lower().strip()

        if text == "❌ Отмена" or text_lower in ["отмена", "меню", "главное меню", "привет", "старт", "начать"]:
            cursor.execute("INSERT OR REPLACE INTO passengers (user_id, step) VALUES (?, 'main_menu')", (user_id,))
            conn.commit()
            send_msg(user_id, "Здравствуйте! Это ТИЗ Груз. Выберите:", main_kb())
            return

        if text == "🚗 Я водитель" or text_lower in ["водитель", "я водитель"]:
            cursor.execute("INSERT OR IGNORE INTO drivers (user_id) VALUES (?)", (user_id,))
            cursor.execute("INSERT OR REPLACE INTO passengers (user_id, step) VALUES (?, 'driver_transport')", (user_id,))
            conn.commit()
            send_msg(user_id, "Какая у вас машина?", transport_kb())
            return

        if step == 'driver_transport':
            if text not in TRANSPORTS:
                send_msg(user_id, "Пожалуйста, выберите из кнопок:", transport_kb())
                return
            cursor.execute("UPDATE drivers SET transport=? WHERE user_id=?", (text, user_id))
            cursor.execute("UPDATE passengers SET step='driver_cities' WHERE user_id=?", (user_id,))
            conn.commit()
            send_msg(
                user_id,
                "Напишите города, по которым вы ездите (через запятую, пробел или с новой строки).\n"
                "Например: Сибай Магнитогорск Челябинск Екатеринбург\n\n"
                "⚠️ Не забудьте указать попутные города, которые проезжаете по пути.",
                keyboard=cancel_kb()
            )
            return

        if step == 'driver_cities':
            cities = parse_cities_list(text)
            if not cities:
                send_msg(user_id, "❌ Напишите хотя бы один город буквами. Например: Сибай Челябинск", keyboard=cancel_kb())
                return
            cursor.execute("UPDATE drivers SET cities=? WHERE user_id=?", (", ".join(cities), user_id))
            cursor.execute("UPDATE passengers SET step='main_menu' WHERE user_id=?", (user_id,))
            conn.commit()
            send_msg(user_id, "✅ Вы зарегистрированы. Города: {}. Ожидайте заказы.".format(", ".join(cities)), main_kb())
            return

        if text == "📦 Отправить груз" or text_lower in ["груз", "отправить груз", "посылка", "отправить посылку"]:
            cursor.execute("INSERT OR REPLACE INTO passengers (user_id, step) VALUES (?, 'get_from')", (user_id,))
            conn.commit()
            send_msg(user_id, "Откуда отправить груз? Напишите название города.", keyboard=cancel_kb())
            return

        if step == 'get_from':
            city = normalize_city(text)
            if not city or len(city) < 2:
                send_msg(user_id, "❌ Напишите название города буквами (например: Сибай):", keyboard=cancel_kb())
                return
            cursor.execute("UPDATE passengers SET point_from=?, step='get_to' WHERE user_id=?", (city, user_id))
            conn.commit()
            send_msg(user_id, "Куда отправить груз? Напишите название города.", keyboard=cancel_kb())
            return

        if step == 'get_to':
            city = normalize_city(text)
            if not city or len(city) < 2:
                send_msg(user_id, "❌ Напишите название города буквами (например: Челябинск):", keyboard=cancel_kb())
                return
            cursor.execute("SELECT point_from FROM passengers WHERE user_id=?", (user_id,))
            row = cursor.fetchone()
            from_city = row[0] if row else None
            if city == from_city:
                send_msg(user_id, "❌ Откуда и куда не могут совпадать. Вы уже отправляете из «{}». Напишите другой город:".format(from_city), keyboard=cancel_kb())
                return
            cursor.execute("UPDATE passengers SET point_to=?, step='get_transport' WHERE user_id=?", (city, user_id))
            conn.commit()
            send_msg(user_id, "Какая машина нужна?", transport_kb())
            return

        if step == 'get_transport':
            if text not in TRANSPORTS:
                send_msg(user_id, "Пожалуйста, выберите из кнопок:", transport_kb())
                return
            cursor.execute("UPDATE passengers SET transport=?, step='get_load_type' WHERE user_id=?", (text, user_id))
            conn.commit()
            send_msg(user_id, "Как отправляем груз — отдельной машиной или попутным догрузом?", load_type_kb())
            return

        if step == 'get_load_type':
            if text not in LOAD_TYPES:
                send_msg(user_id, "Пожалуйста, выберите вариант из кнопок:", load_type_kb())
                return
            clean_load = text.replace("🚛 ", "").replace("📦 ", "")
            cursor.execute("UPDATE passengers SET load_type=?, step='get_cargo' WHERE user_id=?", (clean_load, user_id))
            conn.commit()
            send_msg(user_id, "Что именно отправляете? Напишите кратко.\nНапример: «коленвал», «документы», «коробка с запчастями»", keyboard=cancel_kb())
            return

        if step == 'get_cargo':
            if len(text.strip()) < 2:
                send_msg(user_id, "❌ Напишите хотя бы 2 символа:", keyboard=cancel_kb())
                return
            cursor.execute("UPDATE passengers SET seats=?, step='get_weight' WHERE user_id=?", (text.strip(), user_id))
            conn.commit()
            send_msg(user_id, "Сколько примерно весит груз? Напишите цифру в кг (например: 20).\nЕсли не знаете — напишите «не знаю».", keyboard=cancel_kb())
            return

        if step == 'get_weight':
            t = text.strip().lower()
            if t in ["не знаю", "незнаю", "хз", "-"]:
                weight = "не указан"
            else:
                m = re.search(r'(\d+)', t)
                if m:
                    weight = "{} кг".format(m.group(1))
                else:
                    send_msg(user_id, "❌ Напишите цифру в кг (например: 20) или «не знаю»:", keyboard=cancel_kb())
                    return
            cursor.execute("UPDATE passengers SET weight=?, step='get_day' WHERE user_id=?", (weight, user_id))
            conn.commit()
            send_msg(user_id, "📅 КОГДА ОТПРАВИТЬ?\nНажмите кнопку или напишите дату (например: 25.12.2026):", keyboard=date_kb())
            return

        if step == 'get_day':
            cursor.execute("SELECT point_from FROM passengers WHERE user_id=?", (user_id,))
            row = cursor.fetchone()
            from_city = row[0] if row else None
            if not is_valid_date(text, from_city):
                send_msg(user_id, "❌ Неверная дата. Нажмите кнопку или введите существующую дату не раньше сегодняшней в формате ДД.ММ.ГГГГ:", keyboard=date_kb())
                return
            tz_obj, tz_offset = get_city_tz(from_city)
            formatted_day = parse_order_date(text, tz_obj).strftime("%d.%m.%Y")
            cursor.execute("UPDATE passengers SET day=?, step='get_time' WHERE user_id=?", (formatted_day, user_id))
            conn.commit()
            city_hint = " г. {} (UTC+{})".format(from_city, tz_offset) if from_city else ""
            send_msg(user_id, "🕐 ВО СКОЛЬКО?\nНапишите местное время{} (например: 09:00, 9.00 или 9 00):".format(city_hint), keyboard=cancel_kb())
            return

        if step == 'get_time':
            cursor.execute("SELECT day, point_from FROM passengers WHERE user_id=?", (user_id,))
            row = cursor.fetchone()
            saved_day = row[0] if row else None
            from_city = row[1] if row else None
            if not is_valid_time(text, saved_day, from_city):
                tz_obj, tz_offset = get_city_tz(from_city)
                now = datetime.now(tz_obj)
                send_msg(user_id, "❌ Неверное или уже прошедшее время (в г. {} сейчас {:02d}:{:02d}, UTC+{}). Введите как ЧЧ:ММ:".format(from_city or "отправления", now.hour, now.minute, tz_offset), keyboard=cancel_kb())
                return
            h, m = parse_order_time(text)
            formatted_time = "{:02d}:{:02d}".format(h, m)
            cursor.execute("UPDATE passengers SET time=?, step='get_phone' WHERE user_id=?", (formatted_time, user_id))
            conn.commit()
            send_msg(user_id, "📱 ВВЕДИТЕ НОМЕР ТЕЛЕФОНА в формате +7XXXXXXXXXX или 8XXXXXXXXXX:", keyboard=cancel_kb())
            return

        if step == 'get_phone':
            if not valid_phone(text):
                send_msg(user_id, "❌ Неверный формат. Введите номер: +7XXXXXXXXXX или 8XXXXXXXXXX", keyboard=cancel_kb())
                return
            cleaned = clean_phone(text)
            cursor.execute("UPDATE passengers SET phone=?, step='confirm_order' WHERE user_id=?", (cleaned, user_id))
            conn.commit()
            send_msg(user_id, "Ваш номер: {}\nВсё верно?".format(cleaned), confirm_kb())
            return

        if step == 'confirm_order' and text == "✅ НОМЕР ВЕРНЫЙ":
            cursor.execute("SELECT point_from, point_to, transport, load_type, seats, weight, day, time, phone FROM passengers WHERE user_id=?", (user_id,))
            p = cursor.fetchone()
            if p:
                p_from, p_to, p_transport, p_load_type, p_cargo, p_weight, p_day, p_time, p_phone = p
                if is_order_expired(p_day, p_time, p_from):
                    cursor.execute("UPDATE passengers SET step='main_menu' WHERE user_id=?", (user_id,))
                    conn.commit()
                    send_msg(user_id, "❌ Время отправки этого груза уже прошло. Пожалуйста, оформите заявку заново.", main_kb())
                    return
                cursor.execute(
                    "INSERT INTO orders (passenger_id, order_type, point_from, point_to, transport, load_type, seats, weight, day, time, phone, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,'active')",
                    (user_id, 'cargo', p_from, p_to, p_transport, p_load_type, p_cargo, p_weight, p_day, p_time, p_phone)
                )
                oid = cursor.lastrowid
                conn.commit()
                cursor.execute("UPDATE passengers SET step='main_menu' WHERE user_id=?", (user_id,))
                conn.commit()
                count = broadcast_order(cursor, oid)
                if count > 0:
                    send_msg(user_id, "🎉 Заявка №{} отправлена подходящим водителям ({} чел.)! Ждите звонка.".format(oid, count), main_kb())
                else:
                    send_msg(user_id, "🎉 Заявка №{} сохранена, но на этом маршруте пока нет зарегистрированных водителей с такой машиной.".format(oid), main_kb())
            return

        if step == 'complaint':
            send_msg(ADMIN_ID, "📩 ЖАЛОБА от {}:\n\n{}".format(user_id, text))
            send_msg(user_id, "✅ Спасибо! Жалоба отправлена администратору.", main_kb())
            cursor.execute("UPDATE passengers SET step='main_menu' WHERE user_id=?", (user_id,))
            conn.commit()
            return

        send_msg(user_id, "Выберите действие:", main_kb())
    except Exception as e:
        print("Ошибка в handle_message для {}: {}".format(user_id, e), flush=True)
        traceback.print_exc()
    finally:
        conn.close()


if __name__ == "__main__":
    print("Бот ТИЗ Груз запущен...", flush=True)
    while True:
        try:
            vk_session = VkApi(token=TOKEN)
            vk = vk_session.get_api()
            longpoll = VkBotLongPoll(vk_session, GROUP_ID, wait=15)
            for event in longpoll.listen():
                if event.type == VkBotEventType.MESSAGE_NEW:
                    u_id = event.obj.message.get('from_id')
                    txt = event.obj.message.get('text', '')
                    p_load = event.obj.message.get('payload')
                    if p_load and isinstance(p_load, str):
                        try:
                            p_load = json.loads(p_load)
                        except Exception:
                            p_load = None
                    handle_message(u_id, txt, p_load)
        except requests.exceptions.ReadTimeout:
            continue
        except requests.exceptions.ConnectionError as e:
            print("Потеряно соединение с ВК: {}. Переподключение через 5 секунд...".format(e), flush=True)
            time.sleep(5)
        except Exception as e:
            print("Критическая ошибка LongPoll: {}. Переподключение через 5 секунд...".format(e), flush=True)
            time.sleep(5)
