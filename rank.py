import telebot
from telebot import types
import sqlite3
import random
import datetime
import threading
import os
import re

# --- КОНФИГУРАЦИЯ ---
BOT_TOKEN = '8504923961:AAGsLXKzILsWLOeHh0vNM0yQ7hho50Dx0vM'
ADMIN_IDS = [1588225263]

# Настройки группы для уведомлений
GROUP_ID = -1003348162694  
TOPIC_ID = 29598            

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(SCRIPT_DIR, 'ranking_bot.db')

bot = telebot.TeleBot(BOT_TOKEN)
db_lock = threading.Lock()

# --- БАЗА ДАННЫХ ---
def init_db():
    with db_lock, sqlite3.connect(DB_NAME) as conn:
        cursor = conn.cursor()
        cursor.execute('''CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY, 
            username TEXT, 
            score INTEGER DEFAULT 0, 
            last_played DATE,
            last_change INTEGER DEFAULT 0)''') 
        cursor.execute('''CREATE TABLE IF NOT EXISTS promo_codes (
            code TEXT PRIMARY KEY, value INTEGER, expires_at TEXT)''')
        cursor.execute('''CREATE TABLE IF NOT EXISTS used_promos (
            user_id INTEGER, code_text TEXT, UNIQUE(user_id, code_text))''')
        
        cursor.execute("PRAGMA table_info(users)")
        columns = [column[1] for column in cursor.fetchall()]
        if 'last_change' not in columns:
            cursor.execute("ALTER TABLE users ADD COLUMN last_change INTEGER DEFAULT 0")
            
        conn.commit()

init_db()

# --- ЛОГИКА РАНГОВ ---
def get_rank_name(score):
    if score < 0: return "Рекрут (Меньше 0)"
    STEP, DIVISIONS = 150, 5      
    TIER_SIZE = STEP * DIVISIONS 
    tiers = ["Бронза", "Серебро", "Золото", "Платина", "Алмаз", "Корона"]
    tier_index = score // TIER_SIZE
    
    if tier_index >= len(tiers): 
        return f"Легенда сервера ({score})"
    
    current_tier_name = tiers[tier_index]
    score_in_tier = score % TIER_SIZE
    division_idx = score_in_tier // STEP
    division_num = 5 - division_idx
    return f"{current_tier_name} {division_num}"


# ==========================================
# СНАЧАЛА ИДУТ ОБРАБОТЧИКИ КОМАНД
# ==========================================

# --- КОМАНДА /rstats ---
@bot.message_handler(commands=['rstats'])
def show_stats(message):
    args = message.text.split()
    target_user_id = None
    target_username = None

    if len(args) > 1:
        target_username = args[1].replace('@', '')
    else:
        target_user_id = message.from_user.id

    with db_lock, sqlite3.connect(DB_NAME) as conn:
        cursor = conn.cursor()
        if target_user_id:
            cursor.execute("SELECT username, score, last_change FROM users WHERE user_id = ?", (target_user_id,))
        else:
            cursor.execute("SELECT username, score, last_change FROM users WHERE username = ?", (target_username,))
        
        res = cursor.fetchone()

    if not res:
        bot.reply_to(message, "❌ Игрок не найден в базе данных.")
        return

    name, score, change = res
    change_str = f"+{change}" if change > 0 else f"{change}"
    
    text = (
        f"👤 **Статистика:** @{name}\n"
        f"🏆 **Ранг:** {get_rank_name(score)}\n"
        f"📊 **Всего очков:** {score}\n"
        f"🕒 **Последняя калибровка:** {change_str}"
    )
    bot.reply_to(message, text, parse_mode="Markdown")

# --- КОМАНДА /rtop ---
@bot.message_handler(commands=['rtop'])
def show_top(message):
    with db_lock, sqlite3.connect(DB_NAME) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT username, score FROM users ORDER BY score DESC LIMIT 10")
        rows = cursor.fetchall()

    if not rows:
        bot.reply_to(message, "Список игроков пока пуст.")
        return

    text = "🏆 **ТОП-10 ИГРОКОВ:**\n\n"
    for i, (name, score) in enumerate(rows, 1):
        text += f"{i}. {name} — {score} ({get_rank_name(score)})\n"
    
    bot.reply_to(message, text, parse_mode="Markdown")

# --- КОМАНДА /rank ---
@bot.message_handler(commands=['rank'])
def play_rank(message):
    args = message.text.split()
    user_id = message.from_user.id
    
    # === АДМИНСКАЯ ПРАВКА ===
    if len(args) >= 3 and user_id in ADMIN_IDS:
        try:
            amount = int(args[1])
            target_user = args[2].replace('@', '')
            
            with db_lock, sqlite3.connect(DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT user_id, score FROM users WHERE username = ?", (target_user,))
                res = cursor.fetchone()
                
                if not res:
                    bot.reply_to(message, f"❌ Пользователь @{target_user} не найден.")
                    return
                
                t_id, old_score = res
                new_score = old_score + amount
                cursor.execute("UPDATE users SET score = ?, last_change = ? WHERE user_id = ?", 
                               (new_score, amount, t_id))
                
                bot.reply_to(message, f"✅ Очки @{target_user} изменены.\nБыло: {old_score} → Стало: {new_score}")
                return
        except ValueError:
            bot.reply_to(message, "❌ Ошибка формата. Используйте: `/rank +число @юзер`")
            return

    # === ОБЫЧНАЯ ИГРА ===
    username = message.from_user.username or message.from_user.first_name
    today = datetime.date.today().isoformat()

    with db_lock, sqlite3.connect(DB_NAME) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT score, last_played FROM users WHERE user_id = ?", (user_id,))
        result = cursor.fetchone()
        
        if result and result[1] == today:
            bot.reply_to(message, f"⏳ Ты уже играл сегодня!\n🏆 Твой ранг: {get_rank_name(result[0])}")
            return
            
        change = random.randint(-40, 150)
        old_score = result[0] if result else 0
        new_score = old_score + change
        
        cursor.execute("INSERT OR REPLACE INTO users (user_id, username, score, last_played, last_change) VALUES (?, ?, ?, ?, ?)", 
                       (user_id, username, new_score, today, change))
    
    bot.reply_to(message, 
        f"{'📈' if change >= 0 else '📉'} **Калибровка:** {'+' if change > 0 else ''}{change}\n"
        f"🏆 **Ранг:** {get_rank_name(new_score)} ({new_score} очков)", 
        parse_mode="Markdown")

# --- ПРОМОКОДЫ ---
@bot.message_handler(commands=['code'])
def activate_promo(message):
    args = message.text.split()
    if len(args) < 2:
        bot.reply_to(message, "Используй: /code ПРОМО")
        return
    
    code_input = args[1].lower()
    user_id = message.from_user.id
    username = message.from_user.username or message.from_user.first_name

    with db_lock, sqlite3.connect(DB_NAME) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT value, expires_at FROM promo_codes WHERE code = ?", (code_input,))
        promo = cursor.fetchone()
        
        if not promo or datetime.datetime.now() > datetime.datetime.fromisoformat(promo[1]):
            bot.reply_to(message, "❌ Код не существует или истек.")
            return

        cursor.execute("SELECT 1 FROM used_promos WHERE user_id = ? AND code_text = ?", (user_id, code_input))
        if cursor.fetchone():
            bot.reply_to(message, "❌ Уже активировано.")
            return

        cursor.execute("INSERT OR IGNORE INTO users (user_id, username, score, last_played) VALUES (?, ?, 0, '1970-01-01')", (user_id, username))
        cursor.execute("UPDATE users SET score = score + ? WHERE user_id = ?", (promo[0], user_id))
        cursor.execute("INSERT INTO used_promos (user_id, code_text) VALUES (?, ?)", (user_id, code_input))
    
    bot.reply_to(message, f"✅ Начислено {promo[0]} очков!")

# --- АДМИН-ПАНЕЛЬ ---
@bot.message_handler(commands=['admin'])
def admin_panel(message):
    if message.chat.type == 'private' and message.from_user.id in ADMIN_IDS:
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
        markup.row("➕ Создать промокод", "🗑 Удалить промокод")
        markup.row("📜 Список промокодов", "🔥 Истекшие промокоды")
        markup.row("🧹 Очистить истекшие", "⚠️ Сброс всех очков")
        markup.row("🔙 Выход")
        bot.send_message(message.chat.id, "Управление промокодами и рангами:", reply_markup=markup)

@bot.message_handler(func=lambda m: m.from_user.id in ADMIN_IDS and m.chat.type == 'private')
def admin_actions(message):
    now_str = datetime.datetime.now().isoformat()
    
    if message.text == "➕ Создать промокод":
        msg = bot.send_message(message.chat.id, "Формат: `КОД ОЧКИ ВРЕМЯ` (напр: START 100 1ms 2h)")
        bot.register_next_step_handler(msg, process_add_promo)
        
    elif message.text == "🗑 Удалить промокод":
        msg = bot.send_message(message.chat.id, "Введите промокод для удаления:")
        bot.register_next_step_handler(msg, process_del_promo)
        
    elif message.text == "⚠️ Сброс всех очков":
        msg = bot.send_message(message.chat.id, "⚠️ **ВНИМАНИЕ!**\nЭто действие обнулит очки **ВСЕМ** пользователям навсегда.\n\nДля подтверждения напишите слово: `СБРОС`", parse_mode="Markdown")
        bot.register_next_step_handler(msg, process_reset_global)
        
    elif message.text == "📜 Список промокодов":
        with sqlite3.connect(DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT code, value, expires_at FROM promo_codes WHERE expires_at > ?", (now_str,))
            rows = cursor.fetchall()
            res = "📜 **Активные:**\n" + "\n".join([f"`{r[0]}` ({r[1]} pts) до {r[2][8:10]}.{r[2][5:7]} {r[2][11:16]}" for r in rows]) if rows else "Нет активных."
            bot.send_message(message.chat.id, res, parse_mode="Markdown")
            
    elif message.text == "🔥 Истекшие промокоды":
        with sqlite3.connect(DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT code, value, expires_at FROM promo_codes WHERE expires_at <= ?", (now_str,))
            rows = cursor.fetchall()
            res = "🔥 **Истекли:**\n" + "\n".join([f"`{r[0]}` ({r[1]} pts)" for r in rows]) if rows else "Пусто."
            bot.send_message(message.chat.id, res, parse_mode="Markdown")
            
    elif message.text == "🧹 Очистить истекшие":
        with sqlite3.connect(DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT code FROM promo_codes WHERE expires_at <= ?", (now_str,))
            expired = [r[0] for r in cursor.fetchall()]
            for c in expired: cursor.execute("DELETE FROM used_promos WHERE code_text = ?", (c,))
            cursor.execute("DELETE FROM promo_codes WHERE expires_at <= ?", (now_str,))
        bot.send_message(message.chat.id, f"🧹 Удалено кодов: {len(expired)}")
        
    elif message.text == "🔙 Выход":
        bot.send_message(message.chat.id, "Закрыто.", reply_markup=types.ReplyKeyboardRemove())

def process_add_promo(message):
    try:
        parts = message.text.split()
        name, val = parts[0].lower(), int(parts[1])
        time_str = "".join(parts[2:]).lower()
        matches = re.findall(r'(\d+)(ms|d|h|m)', time_str)
        delta = datetime.timedelta()
        for amount, unit in matches:
            amount = int(amount)
            if unit == 'm': delta += datetime.timedelta(minutes=amount)
            elif unit == 'h': delta += datetime.timedelta(hours=amount)
            elif unit == 'd': delta += datetime.timedelta(days=amount)
            elif unit == 'ms': delta += datetime.timedelta(days=amount * 30)
        end_time = datetime.datetime.now() + delta
        with sqlite3.connect(DB_NAME) as conn:
            conn.execute("INSERT OR REPLACE INTO promo_codes VALUES (?, ?, ?)", (name, val, end_time.isoformat()))
        bot.send_message(message.chat.id, f"✅ Код `{name}` создан.")
        group_msg = f"🎁 **НОВЫЙ ПРОМОКОД!**\n\n🎫 Код: `{name.upper()}`\n💎 Награда: +{val}\n⏳ До: {end_time.strftime('%d.%m %H:%M')}\n\nАктивация: `/code {name.upper()}`"
        bot.send_message(GROUP_ID, group_msg, parse_mode="Markdown", message_thread_id=TOPIC_ID)
    except Exception as e: bot.send_message(message.chat.id, f"❌ Ошибка: {e}")

def process_del_promo(message):
    try:
        if message.text.startswith('/') or message.text in ["🔙 Выход", "➕ Создать промокод"]:
            bot.send_message(message.chat.id, "❌ Удаление отменено.")
            return
        name = message.text.strip().lower()
        with db_lock, sqlite3.connect(DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM promo_codes WHERE code = ?", (name,))
            if not cursor.fetchone():
                bot.send_message(message.chat.id, f"❌ Код `{name}` не найден.", parse_mode="Markdown")
                return
            cursor.execute("DELETE FROM promo_codes WHERE code = ?", (name,))
            cursor.execute("DELETE FROM used_promos WHERE code_text = ?", (name,))
            conn.commit()
        bot.send_message(message.chat.id, f"🗑 Промокод `{name}` удален.", parse_mode="Markdown")
    except Exception as e:
        bot.send_message(message.chat.id, f"❌ Ошибка: {e}")

def process_reset_global(message):
    if message.text == "СБРОС":
        with db_lock, sqlite3.connect(DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET score = 0, last_change = 0")
            conn.commit()
        bot.send_message(message.chat.id, "✅ **УСПЕХ!**\nВсе очки игроков сброшены до 0.", parse_mode="Markdown")
    else:
        bot.send_message(message.chat.id, "❌ Операция отменена. Вы не написали слово СБРОС.")


# ==========================================
# В САМОМ КОНЦЕ - ОБРАБОТКА ОБЫЧНОГО ТЕКСТА
# ==========================================

@bot.message_handler(func=lambda message: message.chat.id == GROUP_ID and message.text and not message.from_user.is_bot)
def check_group_message(message):
    # !!! БЛОКИРУЕМ ОБРАБОТКУ, ЕСЛИ ЭТО ПОХОЖЕ НА КОМАНДУ !!!
    if message.text.startswith('/'):
        return

    user_id = message.from_user.id
    username = message.from_user.username or message.from_user.first_name
    today = datetime.date.today().isoformat()
    
    # Список ключевых слов для начисления очков
    keywords = ["результат", "отчет", "итог", "отработал", "задание", "квест", "готово", "сделано"]
    
    # Проверяем наличие ключевых слов в сообщении
    message_lower = message.text.lower()
    keyword_found = any(keyword in message_lower for keyword in keywords)
    
    if not keyword_found:
        return
    
    with db_lock, sqlite3.connect(DB_NAME) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT last_played, score FROM users WHERE user_id = ?", (user_id,))
        result = cursor.fetchone()
        
        # Проверяем, получал ли пользователь очки сегодня
        if result and result[0] == today:
            # Уже получал очки сегодня
            return
        
        # Начисляем очки за активность (от 1 до 10)
        change = random.randint(1, 10)
        old_score = result[1] if result else 0
        new_score = old_score + change
        
        # Создаем или обновляем запись пользователя
        cursor.execute("INSERT OR REPLACE INTO users (user_id, username, score, last_played, last_change) VALUES (?, ?, ?, ?, ?)",
                       (user_id, username, new_score, today, change))
        
        # Отправляем уведомление в ответ на сообщение
        bot.reply_to(message, 
                     f"🎯 @{username} за активность начислено +{change} очков!\n"
                     f"🏆 Текущий ранг: {get_rank_name(new_score)} ({new_score} очков)")

if __name__ == '__main__':
    print("Бот запущен и слушает сообщения...")
    bot.infinity_polling()