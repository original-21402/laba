import os
import logging
import sqlite3
import re
from datetime import datetime
from typing import Optional, Dict, List
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties

# Загрузка переменных окружения
load_dotenv()

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Конфигурация
BOT_TOKEN = os.getenv('BOT_TOKEN')
ADMIN_IDS = list(map(int, os.getenv('ADMIN_IDS', '').split(','))) if os.getenv('ADMIN_IDS') else []

# Инициализация бота и диспетчера
storage = MemoryStorage()
bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher(storage=storage)


# Состояния для FSM
class AdminStates(StatesGroup):
    waiting_for_group_name = State()
    # Состояния для добавления расписания
    waiting_for_group_selection = State()
    waiting_for_day_selection = State()
    waiting_for_subject = State()
    waiting_for_time_start = State()
    waiting_for_time_end = State()
    waiting_for_teacher = State()
    waiting_for_classroom = State()
    waiting_for_confirmation = State()
    # Состояния для редактирования расписания
    waiting_for_edit_value = State()


# Инициализация базы данных
def init_db():
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS groups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS schedule (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            group_id INTEGER,
            day_of_week INTEGER,
            date DATE,
            subject TEXT NOT NULL,
            time_start TEXT,
            time_end TEXT,
            teacher TEXT,
            classroom TEXT,
            FOREIGN KEY (group_id) REFERENCES groups (id) ON DELETE CASCADE
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            group_id INTEGER,
            is_admin BOOLEAN DEFAULT 0,
            registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (group_id) REFERENCES groups (id) ON DELETE SET NULL
        )
    ''')

    conn.commit()
    conn.close()


init_db()


# Функции для работы с БД
def get_or_create_user(user_id: int, username: str, first_name: str, last_name: str) -> dict:
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()

    cursor.execute('SELECT * FROM users WHERE id = ?', (user_id,))
    user = cursor.fetchone()

    if not user:
        is_admin = user_id in ADMIN_IDS
        cursor.execute('''
            INSERT INTO users (id, username, first_name, last_name, is_admin)
            VALUES (?, ?, ?, ?, ?)
        ''', (user_id, username, first_name, last_name, is_admin))
        conn.commit()
        cursor.execute('SELECT * FROM users WHERE id = ?', (user_id,))
        user = cursor.fetchone()

    conn.close()

    return {
        'id': user[0],
        'username': user[1],
        'first_name': user[2],
        'last_name': user[3],
        'group_id': user[4],
        'is_admin': user[5],
        'registered_at': user[6]
    }


def get_all_groups() -> List[Dict]:
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()
    cursor.execute('SELECT id, name FROM groups ORDER BY name')
    groups = cursor.fetchall()
    conn.close()
    return [{'id': g[0], 'name': g[1]} for g in groups]


def get_group_by_id(group_id: int) -> Optional[Dict]:
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()
    cursor.execute('SELECT id, name FROM groups WHERE id = ?', (group_id,))
    group = cursor.fetchone()
    conn.close()
    if group:
        return {'id': group[0], 'name': group[1]}
    return None


def add_group(group_name: str) -> bool:
    try:
        conn = sqlite3.connect('schedule.db')
        cursor = conn.cursor()
        cursor.execute('INSERT INTO groups (name) VALUES (?)', (group_name,))
        conn.commit()
        conn.close()
        return True
    except sqlite3.IntegrityError:
        return False


def delete_group_with_schedule(group_id: int) -> bool:
    """Удалить группу и всё её расписание"""
    try:
        conn = sqlite3.connect('schedule.db')
        cursor = conn.cursor()

        cursor.execute('DELETE FROM schedule WHERE group_id = ?', (group_id,))
        cursor.execute('UPDATE users SET group_id = NULL WHERE group_id = ?', (group_id,))
        cursor.execute('DELETE FROM groups WHERE id = ?', (group_id,))

        conn.commit()
        conn.close()
        return True
    except Exception as e:
        logger.error(f"Error deleting group with schedule: {e}")
        return False


def add_schedule(group_id: int, day_of_week: int, subject: str, time_start: str, time_end: str, teacher: str,
                 classroom: str, date: str = None):
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO schedule (group_id, day_of_week, date, subject, time_start, time_end, teacher, classroom)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ''', (group_id, day_of_week, date, subject, time_start, time_end, teacher, classroom))
    conn.commit()
    conn.close()


def get_schedule_by_group_and_day(group_id: int, day_of_week: int = None) -> List[Dict]:
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()

    if day_of_week is not None:
        cursor.execute('''
            SELECT id, subject, time_start, time_end, teacher, classroom, day_of_week
            FROM schedule 
            WHERE group_id = ? AND day_of_week = ? AND date IS NULL
            ORDER BY time_start
        ''', (group_id, day_of_week))
    else:
        cursor.execute('''
            SELECT id, subject, time_start, time_end, teacher, classroom, day_of_week
            FROM schedule 
            WHERE group_id = ? AND date IS NULL
            ORDER BY day_of_week, time_start
        ''', (group_id,))

    schedule = cursor.fetchall()
    conn.close()

    return [{
        'id': s[0],
        'subject': s[1],
        'time_start': s[2],
        'time_end': s[3],
        'teacher': s[4],
        'classroom': s[5],
        'day_of_week': s[6]
    } for s in schedule]


def get_schedule_by_id(schedule_id: int) -> Optional[Dict]:
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()
    cursor.execute('''
        SELECT id, group_id, day_of_week, subject, time_start, time_end, teacher, classroom
        FROM schedule 
        WHERE id = ?
    ''', (schedule_id,))
    schedule = cursor.fetchone()
    conn.close()

    if schedule:
        return {
            'id': schedule[0],
            'group_id': schedule[1],
            'day_of_week': schedule[2],
            'subject': schedule[3],
            'time_start': schedule[4],
            'time_end': schedule[5],
            'teacher': schedule[6],
            'classroom': schedule[7]
        }
    return None


def update_schedule(schedule_id: int, field: str, value: str):
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()
    cursor.execute(f'UPDATE schedule SET {field} = ? WHERE id = ?', (value if value else None, schedule_id))
    conn.commit()
    conn.close()


def delete_schedule(schedule_id: int) -> bool:
    try:
        conn = sqlite3.connect('schedule.db')
        cursor = conn.cursor()
        cursor.execute('DELETE FROM schedule WHERE id = ?', (schedule_id,))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        logger.error(f"Error deleting schedule: {e}")
        return False


def get_schedule(group_id: int, target_date: datetime = None) -> List[Dict]:
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()

    if target_date:
        date_str = target_date.strftime('%Y-%m-%d')
        cursor.execute('''
            SELECT subject, time_start, time_end, teacher, classroom 
            FROM schedule 
            WHERE group_id = ? AND date = ?
            ORDER BY time_start
        ''', (group_id, date_str))
    else:
        day_of_week = datetime.now().weekday()
        cursor.execute('''
            SELECT subject, time_start, time_end, teacher, classroom 
            FROM schedule 
            WHERE group_id = ? AND day_of_week = ? AND date IS NULL
            ORDER BY time_start
        ''', (group_id, day_of_week))

    schedule = cursor.fetchall()
    conn.close()

    return [{
        'subject': s[0],
        'time_start': s[1],
        'time_end': s[2],
        'teacher': s[3],
        'classroom': s[4]
    } for s in schedule]


def set_user_group(user_id: int, group_id: int):
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()
    cursor.execute('UPDATE users SET group_id = ? WHERE id = ?', (group_id, user_id))
    conn.commit()
    conn.close()


# Функции валидации
def validate_time(time_str: str) -> bool:
    pattern = r'^([0-1][0-9]|2[0-3]):[0-5][0-9]$'
    return bool(re.match(pattern, time_str))


def validate_classroom(classroom: str) -> bool:
    if not classroom:
        return True
    return bool(re.match(r'^[0-9A-Za-z-]+$', classroom))


def validate_teacher(teacher: str) -> bool:
    if not teacher:
        return True
    return bool(re.search(r'[A-Za-zА-Яа-я]', teacher))


# Клавиатуры
def get_main_keyboard(is_admin: bool = False) -> InlineKeyboardMarkup:
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    buttons = [
        [InlineKeyboardButton(text="📅 Расписание на сегодня", callback_data="schedule_today")],
        [InlineKeyboardButton(text="📆 Расписание на другой день", callback_data="schedule_other")],
        [InlineKeyboardButton(text="👥 Выбрать группу", callback_data="select_group")],
        [InlineKeyboardButton(text="ℹ️ Моя группа", callback_data="my_group")]
    ]
    if is_admin:
        buttons.append([InlineKeyboardButton(text="🔧 Админ панель", callback_data="admin_panel")])
    keyboard.inline_keyboard = buttons
    return keyboard


def get_groups_keyboard() -> InlineKeyboardMarkup:
    groups = get_all_groups()
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for group in groups:
        keyboard.inline_keyboard.append(
            [InlineKeyboardButton(text=group['name'], callback_data=f"select_group_{group['id']}")])
    keyboard.inline_keyboard.append([InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_main")])
    return keyboard


def get_admin_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Добавить группу", callback_data="admin_add_group")],
        [InlineKeyboardButton(text="📝 Добавить расписание", callback_data="admin_add_schedule")],
        [InlineKeyboardButton(text="✏️ Редактировать расписание", callback_data="admin_edit_schedule")],
        [InlineKeyboardButton(text="🗑️ Удалить расписание", callback_data="admin_delete_schedule")],
        [InlineKeyboardButton(text="📊 Список групп", callback_data="admin_list_groups")],
        [InlineKeyboardButton(text="❌ Удалить группу", callback_data="admin_delete_group")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_main")]
    ])


def get_days_selection_keyboard() -> InlineKeyboardMarkup:
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    days = [
        ("Понедельник", 0), ("Вторник", 1), ("Среда", 2),
        ("Четверг", 3), ("Пятница", 4), ("Суббота", 5),
        ("Воскресенье", 6)
    ]
    row = []
    for i, (day_name, day_num) in enumerate(days):
        row.append(InlineKeyboardButton(text=day_name, callback_data=f"select_day_{day_num}"))
        if (i + 1) % 2 == 0 or i == len(days) - 1:
            keyboard.inline_keyboard.append(row)
            row = []
    keyboard.inline_keyboard.append([InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_main")])
    return keyboard


def get_schedule_back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_main")]
    ])


def get_continue_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Добавить еще занятие", callback_data="continue_schedule")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="back_to_main")]
    ])


def get_edit_fields_keyboard(schedule_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📖 Предмет", callback_data=f"edit_field_{schedule_id}_subject")],
        [InlineKeyboardButton(text="🕐 Время начала", callback_data=f"edit_field_{schedule_id}_time_start")],
        [InlineKeyboardButton(text="🕐 Время окончания", callback_data=f"edit_field_{schedule_id}_time_end")],
        [InlineKeyboardButton(text="👨‍🏫 Преподаватель", callback_data=f"edit_field_{schedule_id}_teacher")],
        [InlineKeyboardButton(text="🏛️ Аудитория", callback_data=f"edit_field_{schedule_id}_classroom")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="admin_edit_schedule")]
    ])


def get_edit_back_keyboard(schedule_id: int) -> InlineKeyboardMarkup:
    """Клавиатура с кнопкой назад при редактировании"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 Назад", callback_data=f"back_to_edit_{schedule_id}")]
    ])


def format_schedule(schedule_items: List[Dict], group_name: str, date_str: str) -> str:
    if not schedule_items:
        return f"📭 Расписание для группы {group_name} на {date_str}\n\nЗанятий нет."
    message = f"📚 Расписание для группы {group_name}\n📅 {date_str}\n\n"
    for i, item in enumerate(schedule_items, 1):
        message += f"{i}. {item['subject']}\n"
        if item['time_start'] and item['time_end']:
            message += f"   🕐 {item['time_start']} - {item['time_end']}\n"
        if item['teacher']:
            message += f"   👨‍🏫 {item['teacher']}\n"
        if item['classroom']:
            message += f"   🏛️ Ауд. {item['classroom']}\n"
        message += "\n"
    return message


def format_schedule_for_edit(schedule_items: List[Dict], group_name: str) -> str:
    if not schedule_items:
        return f"📭 Нет расписания для группы {group_name}"
    days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
    message = f"📚 <b>Расписание группы {group_name}</b>\n\n"
    current_day = None
    for item in schedule_items:
        if current_day != item['day_of_week']:
            current_day = item['day_of_week']
            message += f"\n<b>{days[current_day]}:</b>\n"
        message += f"  • {item['subject']} ({item['time_start']}-{item['time_end']})"
        if item['teacher']:
            message += f", {item['teacher']}"
        if item['classroom']:
            message += f", ауд. {item['classroom']}"
        message += f"\n    <i>ID: {item['id']}</i>\n"
    return message


# Обработчики команд
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_data = get_or_create_user(
        message.from_user.id,
        message.from_user.username,
        message.from_user.first_name,
        message.from_user.last_name
    )
    await message.answer(
        f"👋 Здравствуйте, {message.from_user.first_name or 'Студент'}!\n\n"
        f"Я бот для получения расписания занятий в вузе.\n\n"
        f"📌 Для начала работы выберите свою группу с помощью кнопки ниже.\n"
        f"📖 Для справки используйте команду /help",
        reply_markup=get_groups_keyboard()
    )


@dp.message(Command("help"))
async def cmd_help(message: types.Message):
    await message.answer(
        "📖 <b>Справка по использованию бота</b>\n\n"
        "🔹 <b>Основные команды:</b>\n"
        "/start - Начать работу с ботом\n"
        "/help - Показать это сообщение\n"
        "/stop - Остановить бота\n"
        "/cancel - Отменить текущее действие\n\n"
        "🔹 <b>Функции:</b>\n"
        "• Получение расписания на сегодня\n"
        "• Получение расписания на любой день недели\n"
        "• Выбор учебной группы\n"
        "• Просмотр информации о своей группе\n\n"
        "🔹 <b>Для администраторов:</b>\n"
        "• Добавление/удаление групп\n"
        "• Добавление/редактирование/удаление расписания\n"
        "• Просмотр списка групп"
    )


@dp.message(Command("stop"))
async def cmd_stop(message: types.Message):
    await message.answer("👋 До свидания! Если захотите вернуться, просто отправьте /start")


@dp.message(Command("cancel"))
async def cmd_cancel(message: types.Message, state: FSMContext):
    await state.clear()
    user_data = get_or_create_user(
        message.from_user.id,
        message.from_user.username,
        message.from_user.first_name,
        message.from_user.last_name
    )
    await message.answer("❌ Действие отменено.", reply_markup=get_main_keyboard(user_data['is_admin']))


# Обработчики инлайн кнопок
@dp.callback_query(lambda c: c.data == "back_to_main")
async def process_back_to_main(callback_query: CallbackQuery, state: FSMContext):
    await state.clear()
    user_data = get_or_create_user(
        callback_query.from_user.id,
        callback_query.from_user.username,
        callback_query.from_user.first_name,
        callback_query.from_user.last_name
    )
    await callback_query.message.edit_text(
        "🏠 <b>Главное меню</b>\n\nВыберите действие:",
        reply_markup=get_main_keyboard(user_data['is_admin'])
    )
    await callback_query.answer()


@dp.callback_query(lambda c: c.data == "select_group")
async def process_select_group(callback_query: CallbackQuery):
    await callback_query.message.edit_text("👥 <b>Выберите вашу группу:</b>", reply_markup=get_groups_keyboard())
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("select_group_"))
async def process_group_selected(callback_query: CallbackQuery):
    group_id = int(callback_query.data.split("_")[2])
    group = get_group_by_id(group_id)
    if group:
        set_user_group(callback_query.from_user.id, group_id)
        user_data = get_or_create_user(
            callback_query.from_user.id,
            callback_query.from_user.username,
            callback_query.from_user.first_name,
            callback_query.from_user.last_name
        )
        await callback_query.message.edit_text(
            f"✅ Группа <b>{group['name']}</b> успешно выбрана!\n\nТеперь вы можете получать расписание.",
            reply_markup=get_main_keyboard(user_data['is_admin'])
        )
    await callback_query.answer()


@dp.callback_query(lambda c: c.data == "my_group")
async def process_my_group(callback_query: CallbackQuery):
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()
    cursor.execute('SELECT u.group_id, g.name FROM users u LEFT JOIN groups g ON u.group_id = g.id WHERE u.id = ?',
                   (callback_query.from_user.id,))
    result = cursor.fetchone()
    conn.close()
    if result and result[0]:
        await callback_query.answer(f"Ваша группа: {result[1]}", show_alert=True)
    else:
        await callback_query.answer("Вы еще не выбрали группу! Используйте кнопку 'Выбрать группу'.", show_alert=True)


@dp.callback_query(lambda c: c.data == "schedule_today")
async def process_schedule_today(callback_query: CallbackQuery):
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()
    cursor.execute('SELECT u.group_id, g.name FROM users u LEFT JOIN groups g ON u.group_id = g.id WHERE u.id = ?',
                   (callback_query.from_user.id,))
    result = cursor.fetchone()
    conn.close()
    if not result or not result[0]:
        await callback_query.answer("Сначала выберите группу!", show_alert=True)
        return
    group_id, group_name = result
    schedule_items = get_schedule(group_id)
    await callback_query.message.edit_text(
        format_schedule(schedule_items, group_name, datetime.now().strftime("%d.%m.%Y")),
        reply_markup=get_schedule_back_keyboard()
    )
    await callback_query.answer()


@dp.callback_query(lambda c: c.data == "schedule_other")
async def process_schedule_other(callback_query: CallbackQuery):
    await callback_query.message.edit_text("📆 <b>Выберите день недели:</b>", reply_markup=get_days_selection_keyboard())
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("select_day_"))
async def process_selected_day(callback_query: CallbackQuery):
    day_num = int(callback_query.data.split("_")[2])
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()
    cursor.execute('SELECT u.group_id, g.name FROM users u LEFT JOIN groups g ON u.group_id = g.id WHERE u.id = ?',
                   (callback_query.from_user.id,))
    result = cursor.fetchone()
    conn.close()
    if not result or not result[0]:
        await callback_query.answer("Сначала выберите группу!", show_alert=True)
        return
    group_id, group_name = result
    conn = sqlite3.connect('schedule.db')
    cursor = conn.cursor()
    cursor.execute(
        'SELECT subject, time_start, time_end, teacher, classroom FROM schedule WHERE group_id = ? AND day_of_week = ? AND date IS NULL ORDER BY time_start',
        (group_id, day_num))
    schedule_items = cursor.fetchall()
    conn.close()
    days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
    schedule_list = [{'subject': s[0], 'time_start': s[1], 'time_end': s[2], 'teacher': s[3], 'classroom': s[4]} for s
                     in schedule_items]
    await callback_query.message.edit_text(
        format_schedule(schedule_list, group_name, days[day_num]),
        reply_markup=get_schedule_back_keyboard()
    )
    await callback_query.answer()


# Админские обработчики
@dp.callback_query(lambda c: c.data == "admin_panel")
async def process_admin_panel(callback_query: CallbackQuery):
    user_data = get_or_create_user(
        callback_query.from_user.id,
        callback_query.from_user.username,
        callback_query.from_user.first_name,
        callback_query.from_user.last_name
    )
    if not user_data['is_admin']:
        await callback_query.answer("У вас нет прав администратора!", show_alert=True)
        return
    await callback_query.message.edit_text("🔧 <b>Панель администратора</b>\n\nВыберите действие:",
                                           reply_markup=get_admin_keyboard())
    await callback_query.answer()


# Добавление группы
@dp.callback_query(lambda c: c.data == "admin_add_group")
async def process_add_group(callback_query: CallbackQuery, state: FSMContext):
    await callback_query.message.edit_text(
        "➕ Введите название новой группы:\n\nНапример: <b>ИТ-31</b>, <b>ПИ-42</b>\n\n🔙 Для отмены отправьте /cancel")
    await state.set_state(AdminStates.waiting_for_group_name)
    await callback_query.answer()


@dp.message(AdminStates.waiting_for_group_name)
async def process_group_name(message: types.Message, state: FSMContext):
    if message.text == "/cancel":
        await state.clear()
        user_data = get_or_create_user(message.from_user.id, message.from_user.username, message.from_user.first_name,
                                       message.from_user.last_name)
        await message.answer("❌ Добавление группы отменено.", reply_markup=get_main_keyboard(user_data['is_admin']))
        return
    group_name = message.text.strip()
    if add_group(group_name):
        user_data = get_or_create_user(message.from_user.id, message.from_user.username, message.from_user.first_name,
                                       message.from_user.last_name)
        await message.answer(f"✅ Группа <b>{group_name}</b> успешно добавлена!",
                             reply_markup=get_main_keyboard(user_data['is_admin']))
    else:
        await message.answer(f"❌ Группа <b>{group_name}</b> уже существует!", reply_markup=get_admin_keyboard())
    await state.clear()


# Список групп
@dp.callback_query(lambda c: c.data == "admin_list_groups")
async def process_list_groups(callback_query: CallbackQuery):
    groups = get_all_groups()
    if not groups:
        await callback_query.message.edit_text("📊 Список групп пуст.\n\nДобавьте первую группу через админ-панель.",
                                               reply_markup=get_admin_keyboard())
    else:
        text = "📊 <b>Список групп:</b>\n\n"
        for group in groups:
            schedule_items = get_schedule_by_group_and_day(group['id'])
            count = len(schedule_items)
            text += f"• <b>{group['name']}</b> (ID: {group['id']}) - {count} занятий\n"
        text += "\nДля удаления группы используйте кнопку '❌ Удалить группу'"
        await callback_query.message.edit_text(text, reply_markup=get_admin_keyboard())
    await callback_query.answer()


# Удаление группы
@dp.callback_query(lambda c: c.data == "admin_delete_group")
async def process_delete_group(callback_query: CallbackQuery):
    groups = get_all_groups()
    if not groups:
        await callback_query.message.edit_text("📊 Нет групп для удаления.", reply_markup=get_admin_keyboard())
        await callback_query.answer()
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for group in groups:
        schedule_items = get_schedule_by_group_and_day(group['id'])
        count = len(schedule_items)
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(
                text=f"❌ {group['name']} ({count} занятий)",
                callback_data=f"delete_group_confirm_{group['id']}"
            )
        ])
    keyboard.inline_keyboard.append([InlineKeyboardButton(text="🔙 Назад", callback_data="admin_panel")])

    await callback_query.message.edit_text(
        "🗑️ <b>Удаление группы</b>\n\n"
        "Выберите группу для удаления.\n\n"
        "⚠️ <b>ВНИМАНИЕ!</b> При удалении группы будет удалено ВСЁ её расписание!",
        reply_markup=keyboard
    )
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("delete_group_confirm_"))
async def process_confirm_delete_group(callback_query: CallbackQuery):
    group_id = int(callback_query.data.split("_")[3])
    group = get_group_by_id(group_id)
    schedule_items = get_schedule_by_group_and_day(group_id)
    count = len(schedule_items)

    await callback_query.message.edit_text(
        f"⚠️ <b>Подтвердите удаление группы</b>\n\n"
        f"📚 Группа: <b>{group['name']}</b>\n"
        f"📊 Количество занятий в расписании: <b>{count}</b>\n\n"
        f"❓ Вы уверены, что хотите удалить эту группу и всё её расписание?\n\n"
        f"Это действие необратимо!",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Да, удалить группу", callback_data=f"delete_group_final_{group_id}")],
            [InlineKeyboardButton(text="❌ Нет, отмена", callback_data="admin_delete_group")]
        ])
    )
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("delete_group_final_"))
async def process_final_delete_group(callback_query: CallbackQuery):
    group_id = int(callback_query.data.split("_")[3])
    group = get_group_by_id(group_id)

    if group and delete_group_with_schedule(group_id):
        await callback_query.answer(f"Группа {group['name']} и всё её расписание удалены!", show_alert=True)
        await callback_query.message.edit_text(
            f"✅ Группа <b>{group['name']}</b> и всё её расписание успешно удалены!",
            reply_markup=get_admin_keyboard()
        )
    else:
        await callback_query.answer("Ошибка при удалении группы!", show_alert=True)


# Добавление расписания
@dp.callback_query(lambda c: c.data == "admin_add_schedule")
async def process_add_schedule(callback_query: CallbackQuery, state: FSMContext):
    groups = get_all_groups()
    if not groups:
        await callback_query.message.edit_text("Сначала добавьте хотя бы одну группу!",
                                               reply_markup=get_admin_keyboard())
        await callback_query.answer()
        return
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for group in groups:
        keyboard.inline_keyboard.append(
            [InlineKeyboardButton(text=group['name'], callback_data=f"schedule_group_{group['id']}")])
    keyboard.inline_keyboard.append([InlineKeyboardButton(text="🔙 Назад", callback_data="admin_panel")])
    await callback_query.message.edit_text("📝 <b>Добавление расписания - шаг 1/6</b>\n\nВыберите группу:",
                                           reply_markup=keyboard)
    await state.set_state(AdminStates.waiting_for_group_selection)
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("schedule_group_"))
async def process_schedule_group(callback_query: CallbackQuery, state: FSMContext):
    group_id = int(callback_query.data.split("_")[2])
    await state.update_data(group_id=group_id)
    days_keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    days = [("Понедельник", 0), ("Вторник", 1), ("Среда", 2), ("Четверг", 3), ("Пятница", 4), ("Суббота", 5),
            ("Воскресенье", 6)]
    for day_name, day_num in days:
        days_keyboard.inline_keyboard.append(
            [InlineKeyboardButton(text=day_name, callback_data=f"schedule_day_{day_num}")])
    days_keyboard.inline_keyboard.append([InlineKeyboardButton(text="🔙 Назад", callback_data="admin_add_schedule")])
    await callback_query.message.edit_text("📝 <b>Добавление расписания - шаг 2/6</b>\n\nВыберите день недели:",
                                           reply_markup=days_keyboard)
    await state.set_state(AdminStates.waiting_for_day_selection)
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("schedule_day_"))
async def process_schedule_day(callback_query: CallbackQuery, state: FSMContext):
    day_num = int(callback_query.data.split("_")[2])
    await state.update_data(day_of_week=day_num)
    await callback_query.message.edit_text(
        "📝 <b>Добавление расписания - шаг 3/6</b>\n\nВведите название предмета:\n\nНапример: <b>Математика</b>, <b>Физика</b>\n\n🔙 Для отмены отправьте /cancel")
    await state.set_state(AdminStates.waiting_for_subject)
    await callback_query.answer()


@dp.message(AdminStates.waiting_for_subject)
async def process_subject(message: types.Message, state: FSMContext):
    if message.text == "/cancel":
        await state.clear()
        user_data = get_or_create_user(message.from_user.id, message.from_user.username, message.from_user.first_name,
                                       message.from_user.last_name)
        await message.answer("❌ Добавление расписания отменено.", reply_markup=get_main_keyboard(user_data['is_admin']))
        return
    subject = message.text.strip()
    if not subject:
        await message.answer("❌ Название предмета не может быть пустым. Попробуйте еще раз:")
        return
    await state.update_data(subject=subject)
    await message.answer(
        "📝 <b>Добавление расписания - шаг 4/6</b>\n\nВведите время начала занятия в формате <b>ЧЧ:ММ</b>:\n\nНапример: <b>09:00</b>, <b>13:30</b>\n\n🔙 Для отмены отправьте /cancel")
    await state.set_state(AdminStates.waiting_for_time_start)


@dp.message(AdminStates.waiting_for_time_start)
async def process_time_start(message: types.Message, state: FSMContext):
    if message.text == "/cancel":
        await state.clear()
        user_data = get_or_create_user(message.from_user.id, message.from_user.username, message.from_user.first_name,
                                       message.from_user.last_name)
        await message.answer("❌ Добавление расписания отменено.", reply_markup=get_main_keyboard(user_data['is_admin']))
        return
    time_start = message.text.strip()
    if not validate_time(time_start):
        await message.answer(
            "❌ Неверный формат времени!\n\nИспользуйте формат <b>ЧЧ:ММ</b>\nНапример: <b>09:00</b>, <b>13:30</b>\n\nПопробуйте еще раз:")
        return
    await state.update_data(time_start=time_start)
    await message.answer(
        "📝 <b>Добавление расписания - шаг 5/6</b>\n\nВведите время окончания занятия в формате <b>ЧЧ:ММ</b>:\n\nНапример: <b>10:30</b>, <b>15:00</b>\n\n🔙 Для отмены отправьте /cancel")
    await state.set_state(AdminStates.waiting_for_time_end)


@dp.message(AdminStates.waiting_for_time_end)
async def process_time_end(message: types.Message, state: FSMContext):
    if message.text == "/cancel":
        await state.clear()
        user_data = get_or_create_user(message.from_user.id, message.from_user.username, message.from_user.first_name,
                                       message.from_user.last_name)
        await message.answer("❌ Добавление расписания отменено.", reply_markup=get_main_keyboard(user_data['is_admin']))
        return
    time_end = message.text.strip()
    if not validate_time(time_end):
        await message.answer(
            "❌ Неверный формат времени!\n\nИспользуйте формат <b>ЧЧ:ММ</b>\nНапример: <b>10:30</b>, <b>15:00</b>\n\nПопробуйте еще раз:")
        return
    data = await state.get_data()
    time_start = data.get('time_start')
    start_hour, start_min = map(int, time_start.split(':'))
    end_hour, end_min = map(int, time_end.split(':'))
    if start_hour > end_hour or (start_hour == end_hour and start_min >= end_min):
        await message.answer(
            f"❌ Время окончания должно быть позже времени начала!\n\nВремя начала: {time_start}\nПопробуйте еще раз:")
        return
    await state.update_data(time_end=time_end)
    await message.answer(
        "📝 <b>Добавление расписания - шаг 6/6</b>\n\nВведите имя преподавателя (можно пропустить, отправив '-'):\n\nНапример: <b>Иванов И.И.</b>\n\n🔙 Для отмены отправьте /cancel")
    await state.set_state(AdminStates.waiting_for_teacher)


@dp.message(AdminStates.waiting_for_teacher)
async def process_teacher(message: types.Message, state: FSMContext):
    if message.text == "/cancel":
        await state.clear()
        user_data = get_or_create_user(message.from_user.id, message.from_user.username, message.from_user.first_name,
                                       message.from_user.last_name)
        await message.answer("❌ Добавление расписания отменено.", reply_markup=get_main_keyboard(user_data['is_admin']))
        return
    teacher = message.text.strip()
    if teacher == '-':
        teacher = None
    if teacher and not validate_teacher(teacher):
        await message.answer(
            "❌ Неверный формат имени преподавателя!\n\nИмя должно содержать хотя бы одну букву.\nПопробуйте еще раз или отправьте '-' чтобы пропустить:")
        return
    await state.update_data(teacher=teacher)
    await message.answer(
        "📝 <b>Добавление расписания - шаг 6/6</b>\n\nВведите номер аудитории (можно пропустить, отправив '-'):\n\nНапример: <b>101</b>, <b>А-202</b>\n\n🔙 Для отмены отправьте /cancel")
    await state.set_state(AdminStates.waiting_for_classroom)


@dp.message(AdminStates.waiting_for_classroom)
async def process_classroom(message: types.Message, state: FSMContext):
    if message.text == "/cancel":
        await state.clear()
        user_data = get_or_create_user(message.from_user.id, message.from_user.username, message.from_user.first_name,
                                       message.from_user.last_name)
        await message.answer("❌ Добавление расписания отменено.", reply_markup=get_main_keyboard(user_data['is_admin']))
        return
    classroom = message.text.strip()
    if classroom == '-':
        classroom = None
    if classroom and not validate_classroom(classroom):
        await message.answer(
            "❌ Неверный формат аудитории!\n\nАудитория должна содержать цифры, буквы или дефис.\nПопробуйте еще раз или отправьте '-' чтобы пропустить:")
        return
    await state.update_data(classroom=classroom)
    data = await state.get_data()
    group = get_group_by_id(data['group_id'])
    days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
    await message.answer(
        f"✅ <b>Проверьте введенные данные:</b>\n\n"
        f"📚 Группа: <b>{group['name']}</b>\n"
        f"📅 День: <b>{days[data['day_of_week']]}</b>\n"
        f"📖 Предмет: <b>{data['subject']}</b>\n"
        f"🕐 Время: <b>{data['time_start']} - {data['time_end']}</b>\n"
        f"👨‍🏫 Преподаватель: <b>{data.get('teacher') or 'Не указан'}</b>\n"
        f"🏛️ Аудитория: <b>{data.get('classroom') or 'Не указана'}</b>\n\n"
        "Все верно?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Да, сохранить", callback_data="confirm_save")],
            [InlineKeyboardButton(text="❌ Нет, отмена", callback_data="admin_panel")]
        ])
    )
    await state.set_state(AdminStates.waiting_for_confirmation)


@dp.callback_query(lambda c: c.data == "confirm_save")
async def process_confirm_save(callback_query: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    add_schedule(data['group_id'], data['day_of_week'], data['subject'], data['time_start'], data['time_end'],
                 data.get('teacher'), data.get('classroom'), None)
    group = get_group_by_id(data['group_id'])
    days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
    await callback_query.message.edit_text(
        f"✅ <b>Занятие успешно добавлено!</b>\n\n"
        f"📚 Группа: {group['name']}\n"
        f"📅 День: {days[data['day_of_week']]}\n"
        f"📖 Предмет: {data['subject']}\n"
        f"🕐 Время: {data['time_start']} - {data['time_end']}\n\n"
        "Что хотите сделать дальше?",
        reply_markup=get_continue_keyboard()
    )
    await state.clear()
    await callback_query.answer()


@dp.callback_query(lambda c: c.data == "continue_schedule")
async def process_continue_schedule(callback_query: CallbackQuery, state: FSMContext):
    await callback_query.message.edit_text(
        "📝 <b>Добавление расписания</b>\n\nВыберите группу для добавления следующего занятия:",
        reply_markup=get_admin_keyboard())
    await callback_query.answer()


# Редактирование расписания
@dp.callback_query(lambda c: c.data == "admin_edit_schedule")
async def process_edit_schedule(callback_query: CallbackQuery):
    groups = get_all_groups()
    if not groups:
        await callback_query.message.edit_text("Сначала добавьте хотя бы одну группу!",
                                               reply_markup=get_admin_keyboard())
        await callback_query.answer()
        return
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for group in groups:
        keyboard.inline_keyboard.append(
            [InlineKeyboardButton(text=group['name'], callback_data=f"edit_group_{group['id']}")])
    keyboard.inline_keyboard.append([InlineKeyboardButton(text="🔙 Назад", callback_data="admin_panel")])
    await callback_query.message.edit_text("✏️ <b>Редактирование расписания</b>\n\nВыберите группу:",
                                           reply_markup=keyboard)
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("edit_group_"))
async def process_edit_group(callback_query: CallbackQuery):
    group_id = int(callback_query.data.split("_")[2])
    group = get_group_by_id(group_id)
    schedule_items = get_schedule_by_group_and_day(group_id)
    if not schedule_items:
        await callback_query.message.edit_text(
            f"📭 Нет расписания для группы {group['name']}\n\nСначала добавьте расписание через пункт 'Добавить расписание'.",
            reply_markup=get_admin_keyboard())
        await callback_query.answer()
        return
    schedule_text = format_schedule_for_edit(schedule_items, group['name'])
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for item in schedule_items:
        keyboard.inline_keyboard.append([InlineKeyboardButton(text=f"✏️ {item['subject']} ({item['time_start']})",
                                                              callback_data=f"select_schedule_{item['id']}")])
    keyboard.inline_keyboard.append([InlineKeyboardButton(text="🔙 Назад", callback_data="admin_edit_schedule")])
    await callback_query.message.edit_text(f"{schedule_text}\n\nВыберите занятие для редактирования:",
                                           reply_markup=keyboard)
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("select_schedule_"))
async def process_select_schedule(callback_query: CallbackQuery, state: FSMContext):
    schedule_id = int(callback_query.data.split("_")[2])
    schedule = get_schedule_by_id(schedule_id)
    if not schedule:
        await callback_query.answer("Занятие не найдено!", show_alert=True)
        return
    await state.update_data(schedule_id=schedule_id)
    days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
    await callback_query.message.edit_text(
        f"📖 <b>{schedule['subject']}</b>\n"
        f"📅 {days[schedule['day_of_week']]}\n"
        f"🕐 {schedule['time_start']} - {schedule['time_end']}\n"
        f"👨‍🏫 {schedule['teacher'] or 'Не указан'}\n"
        f"🏛️ Ауд. {schedule['classroom'] or 'Не указана'}\n\n"
        "Что хотите изменить?",
        reply_markup=get_edit_fields_keyboard(schedule_id)
    )
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("edit_field_"))
async def process_edit_field(callback_query: CallbackQuery, state: FSMContext):
    parts = callback_query.data.split("_")
    schedule_id = int(parts[2])
    field = "_".join(parts[3:])

    field_names = {
        'subject': 'название предмета',
        'time_start': 'время начала',
        'time_end': 'время окончания',
        'teacher': 'имя преподавателя',
        'classroom': 'номер аудитории'
    }

    if field not in field_names:
        await callback_query.answer(f"Ошибка: неизвестное поле!", show_alert=True)
        return

    await state.update_data(edit_schedule_id=schedule_id, edit_field=field)
    schedule = get_schedule_by_id(schedule_id)
    await state.update_data(current_schedule=schedule)

    current_value = schedule[field] if field in schedule and schedule[field] else "Не указано"
    if not current_value:
        current_value = "Не указано"

    await callback_query.message.edit_text(
        f"✏️ <b>Редактирование {field_names[field]}</b>\n\n"
        f"Текущее значение: <b>{current_value}</b>\n\n"
        f"Введите новое значение:\n\n"
        f"🔙 Для отмены отправьте /cancel",
        reply_markup=get_edit_back_keyboard(schedule_id)
    )
    await state.set_state(AdminStates.waiting_for_edit_value)
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("back_to_edit_"))
async def process_back_to_edit(callback_query: CallbackQuery, state: FSMContext):
    schedule_id = int(callback_query.data.split("_")[3])
    schedule = get_schedule_by_id(schedule_id)
    days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
    await callback_query.message.edit_text(
        f"📖 <b>{schedule['subject']}</b>\n"
        f"📅 {days[schedule['day_of_week']]}\n"
        f"🕐 {schedule['time_start']} - {schedule['time_end']}\n"
        f"👨‍🏫 {schedule['teacher'] or 'Не указан'}\n"
        f"🏛️ Ауд. {schedule['classroom'] or 'Не указана'}\n\n"
        "Что хотите изменить?",
        reply_markup=get_edit_fields_keyboard(schedule_id)
    )
    await callback_query.answer()


@dp.message(AdminStates.waiting_for_edit_value)
async def process_edit_value(message: types.Message, state: FSMContext):
    if message.text == "/cancel":
        await state.clear()
        user_data = get_or_create_user(message.from_user.id, message.from_user.username, message.from_user.first_name,
                                       message.from_user.last_name)
        await message.answer("❌ Редактирование отменено.", reply_markup=get_main_keyboard(user_data['is_admin']))
        return

    data = await state.get_data()
    schedule_id = data.get('edit_schedule_id')
    field = data.get('edit_field')
    current_schedule = data.get('current_schedule')
    new_value = message.text.strip()

    if field == 'time_start':
        if not validate_time(new_value):
            await message.answer(
                "❌ Неверный формат времени!\n\nИспользуйте формат <b>ЧЧ:ММ</b>\nНапример: <b>09:00</b>, <b>13:30</b>\n\nПопробуйте еще раз:")
            return
        if current_schedule and current_schedule.get('time_end'):
            end_hour, end_min = map(int, current_schedule['time_end'].split(':'))
            start_hour, start_min = map(int, new_value.split(':'))
            if start_hour > end_hour or (start_hour == end_hour and start_min >= end_min):
                await message.answer(
                    f"❌ Время начала должно быть раньше времени окончания!\n\nТекущее время окончания: {current_schedule['time_end']}\nПопробуйте еще раз:")
                return
    elif field == 'time_end':
        if not validate_time(new_value):
            await message.answer(
                "❌ Неверный формат времени!\n\nИспользуйте формат <b>ЧЧ:ММ</b>\nНапример: <b>10:30</b>, <b>15:00</b>\n\nПопробуйте еще раз:")
            return
        if current_schedule and current_schedule.get('time_start'):
            start_hour, start_min = map(int, current_schedule['time_start'].split(':'))
            end_hour, end_min = map(int, new_value.split(':'))
            if start_hour > end_hour or (start_hour == end_hour and start_min >= end_min):
                await message.answer(
                    f"❌ Время окончания должно быть позже времени начала!\n\nТекущее время начала: {current_schedule['time_start']}\nПопробуйте еще раз:")
                return
    elif field == 'teacher':
        if new_value == '-':
            new_value = None
        elif new_value and not validate_teacher(new_value):
            await message.answer(
                "❌ Неверный формат имени преподавателя!\n\nИмя должно содержать хотя бы одну букву.\nПопробуйте еще раз или отправьте '-' чтобы очистить:")
            return
    elif field == 'classroom':
        if new_value == '-':
            new_value = None
        elif new_value and not validate_classroom(new_value):
            await message.answer(
                "❌ Неверный формат аудитории!\n\nАудитория должна содержать цифры, буквы или дефис.\nПопробуйте еще раз или отправьте '-' чтобы очистить:")
            return
    elif field == 'subject':
        if not new_value:
            await message.answer("❌ Название предмета не может быть пустым!\n\nПопробуйте еще раз:")
            return

    if new_value == '-':
        new_value = None

    update_schedule(schedule_id, field, new_value)
    await message.answer("✅ Поле успешно обновлено!", reply_markup=get_admin_keyboard())
    await state.clear()


# Удаление расписания
@dp.callback_query(lambda c: c.data == "admin_delete_schedule")
async def process_delete_schedule_menu(callback_query: CallbackQuery):
    groups = get_all_groups()
    if not groups:
        await callback_query.message.edit_text("Сначала добавьте хотя бы одну группу!",
                                               reply_markup=get_admin_keyboard())
        await callback_query.answer()
        return
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for group in groups:
        keyboard.inline_keyboard.append(
            [InlineKeyboardButton(text=group['name'], callback_data=f"delete_schedule_group_{group['id']}")])
    keyboard.inline_keyboard.append([InlineKeyboardButton(text="🔙 Назад", callback_data="admin_panel")])
    await callback_query.message.edit_text("🗑️ <b>Удаление расписания</b>\n\nВыберите группу:", reply_markup=keyboard)
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("delete_schedule_group_"))
async def process_delete_schedule_group(callback_query: CallbackQuery):
    group_id = int(callback_query.data.split("_")[3])
    group = get_group_by_id(group_id)
    schedule_items = get_schedule_by_group_and_day(group_id)
    if not schedule_items:
        await callback_query.message.edit_text(f"📭 Нет расписания для группы {group['name']}",
                                               reply_markup=get_admin_keyboard())
        await callback_query.answer()
        return
    schedule_text = format_schedule_for_edit(schedule_items, group['name'])
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for item in schedule_items:
        keyboard.inline_keyboard.append([InlineKeyboardButton(text=f"🗑️ {item['subject']} ({item['time_start']})",
                                                              callback_data=f"delete_item_{item['id']}")])
    keyboard.inline_keyboard.append([InlineKeyboardButton(text="🔙 Назад", callback_data="admin_delete_schedule")])
    await callback_query.message.edit_text(f"{schedule_text}\n\nВыберите занятие для удаления:", reply_markup=keyboard)
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("delete_item_"))
async def process_delete_item(callback_query: CallbackQuery):
    schedule_id = int(callback_query.data.split("_")[2])
    schedule = get_schedule_by_id(schedule_id)
    if not schedule:
        await callback_query.answer("Занятие не найдено!", show_alert=True)
        return
    days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
    await callback_query.message.edit_text(
        f"⚠️ <b>Подтвердите удаление</b>\n\n"
        f"📖 {schedule['subject']}\n"
        f"📅 {days[schedule['day_of_week']]}\n"
        f"🕐 {schedule['time_start']} - {schedule['time_end']}\n\n"
        f"Вы уверены, что хотите удалить это занятие?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"confirm_delete_{schedule_id}")],
            [InlineKeyboardButton(text="❌ Нет, отмена", callback_data="admin_delete_schedule")]
        ])
    )
    await callback_query.answer()


@dp.callback_query(lambda c: c.data.startswith("confirm_delete_"))
async def process_confirm_delete(callback_query: CallbackQuery):
    schedule_id = int(callback_query.data.split("_")[2])
    if delete_schedule(schedule_id):
        await callback_query.answer("Занятие удалено!", show_alert=True)
        await callback_query.message.edit_text("✅ Занятие успешно удалено!", reply_markup=get_admin_keyboard())
    else:
        await callback_query.answer("Ошибка при удалении!", show_alert=True)


# Запуск бота
async def main():
    logger.info("Starting bot...")
    await dp.start_polling(bot, skip_updates=True)


if __name__ == '__main__':
    import asyncio

    asyncio.run(main())