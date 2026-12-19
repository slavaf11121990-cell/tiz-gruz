import os
import re
import sys
import time
import sqlite3
import json
import traceback
import requests
from datetime import date, datetime, timedelta
from vk_api import VkApi
from vk_api.utils import get_random_id
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType
from vk_api.keyboard import VkKeyboard, VkKeyboardColor

def log(msg):
    print(msg, flush=True)

TOKEN = os.environ.get('VK_TOKEN')
GROUP_ID = int(os.environ.get('GROUP_ID', 244280030))
ADMIN_ID = int(os.environ.get('ADMIN_ID', 572959468))

if not TOKEN:
    log("ОШИБКА: Не задана переменная окружения VK_TOKEN!")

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
    "нн": "Нижний Новгород",
    "нижний": "Нижний Новгород",
    "рнд": "Ростов-на-Дону",
    "ростов": "Ростов-на-Дону",
    "пыть ях": "Пыть-Ях",
    "пытьях": "Пыть-Ях",
    "юганск": "Нефтеюганск",
    "уренгой": "Новый Уренгой",
    "нур": "Новый Уренгой",
    "тарко сале": "Тарко-Сале",
    "таркосале": "Тарко-Сале",
    "южно-уральск": "Южноуральск",
    "южно уральск": "Южноуральск",
    "кизил": "Кизильское",
}

MULTI_WORD_CITIES = {
    "нижний новгород",
    "великий новгород",
    "ростов на дону",
    "набережные челны",
    "новый уренгой",
    "старый оскол",
    "сергиев посад",
    "орехово зуево",
    "каменск уральский",
    "каменск шахтинский",
    "ханты мансийск",
    "йошкар ола",
    "улан удэ",
    "комсомольск на амуре",
    "петропавловск камчатский",
    "южно сахалинск",
    "минеральные воды",
    "белая калитка",
    "красный сулин",
    "верхняя пышма",
    "нижний тагил",
    "великие луки",
    "вышний волочек",
    "вышний волочёк",
    "переславль залесский",
    "гусь хрустальный",
    "вятские поляны",
    "красные баки",
    "белая холуница",
    "соль илецк",
    "горно алтайск",
    "ленинск кузнецкий",
    "анжеро судженск",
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
    "🚛 Вся машина (отдельный рейс)",
    "📦 Попутный догруз",
]

LEGACY_TRANSPORT_MAP = {
    "Легковая до 800 кг (фургон, пикап)": "Легковая до 800 кг (фургон)",
}

PHONE_RE = re.compile(r'^(\+7|7|8)\d{10}$')
CITY_RE = re.compile(r'^[а-яА-ЯёЁa-zA-Z\s\-]{2,40}$')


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


def date_kb():
    kb = VkKeyboard(one_time=False, inline=True)
    kb.add_button("Сегодня", color=VkKeyboardColor.PRIMARY)
    kb.add_button("Завтра", color=VkKeyboardColor.PRIMARY)
    kb.add_line()
    kb.add_button("❌ Отмена", color=VkKeyboardColor.NEGATIVE)
    return kb.get_keyboard()


def transport_kb():
    kb = VkKeyboard(one_time=False, inline=True)
    kb.add_button("Легковая до 400 кг", color=VkKeyboardColor.SECONDARY)
    kb.add_line()
    kb.add_button("Легковая до 800 кг (фургон)", color=VkKeyboardColor.SECONDARY)
    kb.add_line()
    kb.add_button("Грузовая открытая 5–10 т", color=VkKeyboardColor.SECONDARY)
    kb.add_line()
    kb.add_button("Грузовая закрытая 5–10 т", color=VkKeyboardColor.SECONDARY)
    kb.add_line()
    kb.add_button("Автомобиль свыше 10 т", color=VkKeyboardColor.SECONDARY)
    kb.add_line()
    kb.add_button("Длинномер", color=VkKeyboardColor.SECONDARY)
    kb.add_button("❌ Отмена", color=VkKeyboardColor.NEGATIVE)
    return kb.get_keyboard()


def load_type_kb():
    kb = VkKeyboard(one_time=False, inline=True)
    kb.add_button("🚛 Вся машина (отдельный рейс)", color=VkKeyboardColor.PRIMARY)
    kb.add_line()
    kb.add_button("📦 Попутный догруз", color=VkKeyboardColor.SECONDARY)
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
    t = " ".join(text.strip().split())
    if not CITY_RE.match(t):
        return None
    low = t.lower()
    if low in CITY_ALIASES:
        return CITY_ALIASES[low]
    return t.title()


def parse_driver_cities(text):
    chunks = re.split(r'[,;\n\.]+', text)
    result = []
    for chunk in chunks:
        chunk = " ".join(chunk.strip().split())
        if not chunk:
            continue
        low = chunk.lower()
        if low in CITY_ALIASES or low in MULTI_WORD_CITIES or "-" in chunk or " " not in chunk:
            norm = normalize_city(chunk)
            if not norm:
                return None, chunk
            if norm not in result:
                result.append(norm)
        else:
            words = chunk.split(" ")
            i = 0
            while i < len(words):
                matched_multi = False
                if i + 2 < len(words):
                    three = " ".join(words[i:i+3]).lower()
                    if three in MULTI_WORD_CITIES:
                        norm = normalize_city(three)
                        if norm and norm not in result:
                            result.append(norm)
                        i += 3
                        matched_multi = True
                if not matched_multi and i + 1 < len(words):
                    two = " ".join(words[i:i+2]).lower()
                    if two in MULTI_WORD_CITIES:
                        norm = normalize_city(two)
                        if norm and norm not in result:
                            result.append(norm)
                        i += 2
                        matched_multi = True
                if not matched_multi:
                    norm = normalize_city(words[i])
                    if not norm:
                        return None, words[i]
                    if norm not in result:
                        result.append(norm)
                    i += 1
    return result, None


def normalize_transport(text):
    t = text.strip()
    if t in LEGACY_TRANSPORT_MAP:
        return LEGACY_TRANSPORT_MAP[t]
    return t


def parse_user_date(text):
    t = text.strip().lower()
    if t == "сегодня":
        d = date.today()
        return d, d.strftime("%d.%m.%Y")
    if t == "завтра":
        d = date.today() + timedelta(days=1)
        return d, d.strftime("%d.%m.%Y")
    clean_text = t.replace(" ", ".").replace("-", ".").replace("/", ".")
    match = re.match(r'^(\d{1,2})\.(\d{1,2})\.(\d{2,4})$', clean_text)
    if not match:
        return None, None
    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if year < 100:
        year += 2000
    try:
        d = date(year, month, day)
    except ValueError:
        return None, None
    if d < date.today():
        return None, None
    return d, d.strftime("%d.%m.%Y")


def is_valid_time(text):
    clean_text = text.strip().replace(".", ":").replace(" ", ":").replace("-", ":")
    match = re.match(r'^(\d{1,2}):(\d{2})$', clean_text)
    if not match:
        return False
    hours, minutes = int(match.group(1)), int(match.group(2))
    return 0 <= hours <= 23 and 0 <= minutes <= 59


def format_time(text):
    clean_text = text.strip().replace(".", ":").replace(" ", ":").replace("-", ":")
    match = re.match(r'^(\d{1,2}):(\d{2})$', clean_text)
    if not match:
        return text.strip()
    return "{:02d}:{}".format(int(match.group(1)), match.group(2))


def clean_phone(text):
    return re.sub(r'[\s\-\(\)]', '', text.strip())


def valid_phone(text):
    return bool(PHONE_RE.match(clean_phone(text)))


def parse_order_date(day_str):
    clean = day_str.strip().replace(" ", ".").replace("-", ".")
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


def driver_matches(driver_cities, driver_transport, p_from, p_to, p_transport):
    if not driver_cities or not driver_transport:
        return False
    cities = [c.strip().lower() for c in driver_cities.split(",") if c.strip()]
    if (p_from.lower() not in cities) and (p_to.lower() not in cities):
        return False
    norm_drv = normalize_transport(driver_transport)
    norm_ord = normalize_transport(p_transport)
    return norm_drv == norm_ord


def broadcast_order(cursor, order_id):
    cursor.execute(
        "SELECT passenger_id, order_type, point_from, point_to, transport, load_type, seats, weight, day, time FROM orders WHERE order_id = ?",
        (order_id,)
    )
    o = cursor.fetchone()
    if not o:
        return 0
    p_id, o_type, p_from, p_to, p_transport, p_load_type, p_seats, p_weight, p_day, p_time = o
    format_str = p_load_type if p_load_type else "не указан"

    order_date = parse_order_date(p_day)
    if order_date is None:
        log("Заказ №{}: не удалось распарсить дату '{}', не рассылаю.".format(order_id, p_day))
        cursor.execute("UPDATE orders SET status='expired' WHERE order_id=?", (order_id,))
        return 0
    if order_date < date.today():
        log("Заказ №{} на {} просрочен, не рассылаю.".format(order_id, p_day))
        cursor.execute("UPDATE orders SET status='expired' WHERE order_id=?", (order_id,))
        return 0

    order_text = (
        "📦 НОВЫЙ ГРУЗ №{}!\n\n"
        "📍 Откуда: {}\n"
        "🎯 Куда: {}\n"
        "🚗 Машина: {}\n"
        "📋 Формат: {}\n"
        "📦 Груз: {}\n"
        "⚖️ Вес: {}\n"
        "📅 Дата: {}\n"
        "🕐 Время: {}\n\n"
        "⚠️ Номер телефона будет доступен после нажатия кнопки!"
    ).format(order_id, p_from, p_to, p_transport, format_str, p_seats, p_weight, p_day, p_time)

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
                log("Не удалось отправить заказ водителю {}: {}".format(driver_id, e))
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

        if payload:
            ptype = payload.get("type")
            oid = payload.get("order_id")

            if ptype == "take_order":
                cursor.execute(
                    "SELECT passenger_id, order_type, point_from, point_to, phone, status, driver_id, day FROM orders WHERE order_id = ?",
                    (oid,)
                )
                o = cursor.fetchone()
                if o:
                    p_id, o_type, p_from, p_to, p_phone, status, cur_drv, p_day = o

                    if p_id == user_id:
                        send_msg(user_id, "❌ Вы не можете взять собственный заказ.", main_kb())
                        return

                    order_date = parse_order_date(p_day)
                    if order_date is None or order_date < date.today():
                        cursor.execute("UPDATE orders SET status='expired' WHERE order_id=?", (oid,))
                        conn.commit()
                        send_msg(user_id, "❌ Заказ №{} уже устарел (дата отправки: {}). Он больше не актуален.".format(oid, p_day), main_kb())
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
                cursor.execute("SELECT passenger_id, driver_id, status FROM orders WHERE order_id=?", (oid,))
                o = cursor.fetchone()
                if o:
                    p_id, d_id, st = o
                    if p_id == user_id:
                        if st == 'cancelled':
                            send_msg(user_id, "Эта заявка уже отменена.", main_kb())
                            return
                        cursor.execute("UPDATE orders SET status='cancelled' WHERE order_id=?", (oid,))
                        conn.commit()
                        send_msg(user_id, "❌ Вы отменили заявку №{}.".format(oid), main_kb())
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
            send_msg(user_id, "Здравствуйте! Это ТИЗ Груз. Выберите действие:", main_kb())
            return

        if text == "🚗 Я водитель" or text_lower in ["водитель", "я водитель"]:
            cursor.execute("INSERT OR IGNORE INTO drivers (user_id) VALUES (?)", (user_id,))
            cursor.execute("INSERT OR REPLACE INTO passengers (user_id, step) VALUES (?, 'driver_transport')", (user_id,))
            conn.commit()
            send_msg(user_id, "Какая у вас машина?", transport_kb())
            return

        if step == 'driver_transport':
            norm_t = normalize_transport(text)
            if norm_t not in TRANSPORTS:
                send_msg(user_id, "Пожалуйста, выберите тип машины из кнопок:", transport_kb())
                return
            cursor.execute("UPDATE drivers SET transport=? WHERE user_id=?", (norm_t, user_id))
            cursor.execute("UPDATE passengers SET step='driver_cities' WHERE user_id=?", (user_id,))
            conn.commit()
            send_msg(
                user_id,
                "Напишите города, по которым вы хотите ездить (через запятую или пробел).\n"
                "Например: Омск, Новосибирск, Томск.\n\n"
                "⚠️ Не забудьте указать попутные города — те, которые вы проезжаете по пути.\n"
                "Например: Омск, Барабинск, Новосибирск",
                keyboard=cancel_kb()
            )
            return

        if step == 'driver_cities':
            cities, bad_word = parse_driver_cities(text)
            if bad_word:
                send_msg(user_id, "❌ Некорректное название города: «{}». Используйте только буквы и дефисы (например: Омск, Новосибирск):".format(bad_word), keyboard=cancel_kb())
                return
            if not cities:
                send_msg(user_id, "❌ Напишите хотя бы один город. Например: Омск, Новосибирск", keyboard=cancel_kb())
                return
            cursor.execute("UPDATE drivers SET cities=? WHERE user_id=?", (", ".join(cities), user_id))
            cursor.execute("UPDATE passengers SET step='main_menu' WHERE user_id=?", (user_id,))
            conn.commit()
            send_msg(user_id, "✅ Вы зарегистрированы!\nВаши города: {}.\nОжидайте заказы.".format(", ".join(cities)), main_kb())
            return

        if text == "📦 Отправить груз" or text_lower in ["груз", "отправить груз", "посылка", "отправить посылку"]:
            cursor.execute("INSERT OR REPLACE INTO passengers (user_id, step) VALUES (?, 'get_from')", (user_id,))
            conn.commit()
            send_msg(user_id, "Откуда отправить груз? Напишите название города.", keyboard=cancel_kb())
            return

        if step == 'get_from':
            city = normalize_city(text)
            if not city:
                send_msg(user_id, "❌ Напишите корректное название города (только буквы, например: Омск):", keyboard=cancel_kb())
                return
            cursor.execute("UPDATE passengers SET point_from=?, step='get_to' WHERE user_id=?", (city, user_id))
            conn.commit()
            send_msg(user_id, "Куда отправить груз? Напишите название города.", keyboard=cancel_kb())
            return

        if step == 'get_to':
            city = normalize_city(text)
            if not city:
                send_msg(user_id, "❌ Напишите корректное название города (только буквы, например: Новосибирск):", keyboard=cancel_kb())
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
            norm_t = normalize_transport(text)
            if norm_t not in TRANSPORTS:
                send_msg(user_id, "Пожалуйста, выберите тип машины из кнопок:", transport_kb())
                return
            cursor.execute("UPDATE passengers SET transport=?, step='get_load_type' WHERE user_id=?", (norm_t, user_id))
            conn.commit()
            send_msg(user_id, "Нужна вся машина целиком или отправите попутным догрузом?", load_type_kb())
            return

        if step == 'get_load_type':
            if text not in LOAD_TYPES:
                send_msg(user_id, "Пожалуйста, выберите вариант из кнопок:", load_type_kb())
                return
            clean_lt = "Вся машина" if "Вся машина" in text else "Попутный догруз"
            cursor.execute("UPDATE passengers SET load_type=?, step='get_cargo' WHERE user_id=?", (clean_lt, user_id))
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
            send_msg(user_id, "📅 КОГДА ОТПРАВИТЬ?\nНажмите «Сегодня» / «Завтра» или напишите дату (например: 25.12.2026):", keyboard=date_kb())
            return

        if step == 'get_day':
            parsed_d, formatted_d = parse_user_date(text)
            if not parsed_d:
                send_msg(user_id, "❌ Неверная дата. Нажмите кнопку или введите дату не раньше сегодняшней в формате ДД.ММ.ГГГГ (например: 25.12.2026):", keyboard=date_kb())
                return
            cursor.execute("UPDATE passengers SET day=?, step='get_time' WHERE user_id=?", (formatted_d, user_id))
            conn.commit()
            send_msg(user_id, "🕐 ВО СКОЛЬКО?\nНапишите время (например: 09:00, 9.00 или 9 00):", keyboard=cancel_kb())
            return

        if step == 'get_time':
            if not is_valid_time(text):
                send_msg(user_id, "❌ Неверный формат или несуществующее время. Введите как ЧЧ:ММ (например: 09:00):", keyboard=cancel_kb())
                return
            cursor.execute("UPDATE passengers SET time=?, step='get_phone' WHERE user_id=?", (format_time(text), user_id))
            conn.commit()
            send_msg(user_id, "📱 ВВЕДИТЕ НОМЕР ТЕЛЕФОНА в формате +7XXXXXXXXXX или 8XXXXXXXXXX:", keyboard=cancel_kb())
            return

        if step == 'get_phone':
            if not valid_phone(text):
                send_msg(user_id, "❌ Неверный формат. Введите номер: +7XXXXXXXXXX или 8XXXXXXXXXX", keyboard=cancel_kb())
                return
            cursor.execute("UPDATE passengers SET phone=?, step='confirm_order' WHERE user_id=?", (clean_phone(text), user_id))
            conn.commit()
            send_msg(user_id, "Ваш номер: {}\nВсё верно?".format(clean_phone(text)), confirm_kb())
            return

        if step == 'confirm_order' and text == "✅ НОМЕР ВЕРНЫЙ":
            cursor.execute("SELECT point_from, point_to, transport, load_type, seats, weight, day, time, phone FROM passengers WHERE user_id=?", (user_id,))
            p = cursor.fetchone()
            if p:
                p_from, p_to, p_transport, p_load_type, p_cargo, p_weight, p_day, p_time, p_phone = p
                cursor.execute(
                    "INSERT INTO orders (passenger_id, order_type, point_from, point_to, transport, load_type, seats, weight, day, time, phone, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,'active')",
                    (user_id, 'cargo', p_from, p_to, p_transport, p_load_type, p_cargo, p_weight, p_day, p_time, p_phone)
                )
                oid = cursor.lastrowid
                conn.commit()
                cursor.execute("UPDATE passengers SET step='main_menu' WHERE user_id=?", (user_id,))
                conn.commit()
                sent_cnt = broadcast_order(cursor, oid)
                if sent_cnt > 0:
                    send_msg(user_id, "🎉 Заявка №{} отправлена подходящим водителям ({} чел.)! Ждите звонка.".format(oid, sent_cnt), main_kb())
                else:
                    send_msg(user_id, "🎉 Заявка №{} создана! Как только водитель на подходящей машине по вашему маршруту выйдет на связь, он увидит заказ.".format(oid), main_kb())
            return

        if step == 'complaint':
            send_msg(ADMIN_ID, "📩 ЖАЛОБА от {}:\n\n{}".format(user_id, text))
            send_msg(user_id, "✅ Спасибо! Жалоба отправлена администратору.", main_kb())
            cursor.execute("UPDATE passengers SET step='main_menu' WHERE user_id=?", (user_id,))
            conn.commit()
            return

        send_msg(user_id, "Выберите действие:", main_kb())
    finally:
        conn.close()


if __name__ == "__main__":
    log("Бот ТИЗ Груз запущен (GROUP_ID={})...".format(GROUP_ID))
    while True:
        try:
            vk_session = VkApi(token=TOKEN)
            vk = vk_session.get_api()
            longpoll = VkBotLongPoll(vk_session, GROUP_ID, wait=15)
            log("Подключение к LongPoll ВК успешно!")
            for event in longpoll.listen():
                if event.type == VkBotEventType.MESSAGE_NEW:
                    u_id = event.obj.message.get('from_id')
                    txt = event.obj.message.get('text', '')
                    p_load = event.obj.message.get('payload')
                    log("Входящее сообщение от {}: {}".format(u_id, txt))
                    if p_load and isinstance(p_load, str):
                        try:
                            p_load = json.loads(p_load)
                        except Exception:
                            p_load = None
                    try:
                        handle_message(u_id, txt, p_load)
                    except Exception as e:
                        log("Ошибка при обработке сообщения от {}: {}".format(u_id, e))
                        log(traceback.format_exc())
        except requests.exceptions.ReadTimeout:
            continue
        except requests.exceptions.ConnectionError as e:
            log("Потеряно соединение с ВК: {}. Переподключение через 5 секунд...".format(e))
            time.sleep(5)
        except Exception as e:
            log("Критическая ошибка LongPoll: {}. Переподключение через 5 секунд...".format(e))
            log(traceback.format_exc())
            time.sleep(5)
