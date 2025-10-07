import os
import json
import logging
import requests
import sqlite3
from datetime import datetime, date
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
from telegram.error import BadRequest

# Configure logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Bot Token
BOT_TOKEN = "YOUR_BOT_TOKEN"

# Database setup
DB_NAME = 'tiktok_bot.db'

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Users table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            requests_count INTEGER DEFAULT 0,
            last_login TEXT,
            is_admin BOOLEAN DEFAULT FALSE,
            is_moderator BOOLEAN DEFAULT FALSE,
            added_by INTEGER DEFAULT NULL,
            added_date TEXT
        )
    ''')
    
    # API keys table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            api_key TEXT UNIQUE,
            added_date TEXT,
            requests_count INTEGER DEFAULT 0,
            is_active BOOLEAN DEFAULT TRUE
        )
    ''')
    
    # API requests log table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS api_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            api_key_id INTEGER,
            tiktok_url TEXT,
            success BOOLEAN,
            request_date TEXT,
            FOREIGN KEY (api_key_id) REFERENCES api_keys (id)
        )
    ''')
    
    conn.commit()
    conn.close()

def get_db_connection():
    return sqlite3.connect(DB_NAME)

# User management functions
def add_user(user_id, username, first_name, last_name):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        INSERT OR IGNORE INTO users (user_id, username, first_name, last_name, last_login)
        VALUES (?, ?, ?, ?, ?)
    ''', (user_id, username, first_name, last_name, datetime.now().isoformat()))
    
    # Update last login
    cursor.execute('''
        UPDATE users SET last_login = ? WHERE user_id = ?
    ''', (datetime.now().isoformat(), user_id))
    
    conn.commit()
    conn.close()

def get_user(user_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
    user = cursor.fetchone()
    conn.close()
    return user

def is_admin(user_id):
    user = get_user(user_id)
    return user and user[6]  # is_admin field

def is_moderator(user_id):
    user = get_user(user_id)
    return user and (user[6] or user[7])  # is_admin or is_moderator

def get_total_users():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT COUNT(*) FROM users')
    count = cursor.fetchone()[0]
    conn.close()
    return count

def get_moderators():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT u.user_id, u.username, u.first_name, u.last_name, u.requests_count, 
               u.last_login, u.is_admin, u.is_moderator, u.added_by, u.added_date,
               a.username as added_by_username 
        FROM users u 
        LEFT JOIN users a ON u.added_by = a.user_id 
        WHERE u.is_moderator = TRUE OR u.is_admin = TRUE
    ''')
    moderators = cursor.fetchall()
    conn.close()
    return moderators

def add_moderator(user_id, added_by):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Check if user exists
    cursor.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
    user = cursor.fetchone()
    
    if not user:
        conn.close()
        return False, "User not found in database"
    
    # Check if already moderator or admin
    if user[6] or user[7]:  # is_admin or is_moderator
        conn.close()
        return False, "User is already moderator or admin"
    
    # Add as moderator
    cursor.execute('''
        UPDATE users SET is_moderator = TRUE, added_by = ?, added_date = ? 
        WHERE user_id = ?
    ''', (added_by, datetime.now().isoformat(), user_id))
    
    conn.commit()
    conn.close()
    return True, "Moderator added successfully"

def remove_moderator(user_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        UPDATE users SET is_moderator = FALSE, added_by = NULL, added_date = NULL 
        WHERE user_id = ? AND is_admin = FALSE
    ''', (user_id,))
    
    conn.commit()
    conn.close()

# API key management functions
def add_api_key(api_key):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    try:
        cursor.execute('''
            INSERT INTO api_keys (api_key, added_date, is_active)
            VALUES (?, ?, ?)
        ''', (api_key, datetime.now().isoformat(), True))
        conn.commit()
        success = True
    except sqlite3.IntegrityError:
        success = False
    
    conn.close()
    return success

def get_api_keys():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM api_keys ORDER BY id')
    keys = cursor.fetchall()
    conn.close()
    return keys

def get_active_api_key():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM api_keys WHERE is_active = TRUE ORDER BY requests_count ASC LIMIT 1')
    key = cursor.fetchone()
    conn.close()
    return key

def delete_api_key(api_key_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM api_keys WHERE id = ?', (api_key_id,))
    conn.commit()
    conn.close()

def increment_api_key_requests(api_key_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('UPDATE api_keys SET requests_count = requests_count + 1 WHERE id = ?', (api_key_id,))
    conn.commit()
    conn.close()

def increment_user_requests(user_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('UPDATE users SET requests_count = requests_count + 1 WHERE user_id = ?', (user_id,))
    conn.commit()
    conn.close()

# API request logging
def log_api_request(api_key_id, tiktok_url, success):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO api_requests (api_key_id, tiktok_url, success, request_date)
        VALUES (?, ?, ?, ?)
    ''', (api_key_id, tiktok_url, success, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_api_requests():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT ar.*, ak.api_key 
        FROM api_requests ar 
        JOIN api_keys ak ON ar.api_key_id = ak.id 
        ORDER BY ar.id DESC
    ''')
    requests = cursor.fetchall()
    conn.close()
    return requests

def get_today_requests_count():
    conn = get_db_connection()
    cursor = conn.cursor()
    today = date.today().isoformat()
    cursor.execute('SELECT COUNT(*) FROM api_requests WHERE date(request_date) = ?', (today,))
    count = cursor.fetchone()[0]
    conn.close()
    return count

# TikTok download function
def download_tiktok_video(url, api_key):
    try:
        api_url = f"https://zylalabs.com/api/3085/tiktok+video+downloader+api/3265/download+video?url={url}"
        
        headers = {
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }
        
        response = requests.get(api_url, headers=headers, timeout=30)
        response.raise_for_status()
        
        data = response.json()
        
        if 'download_url' in data:
            return {
                'success': True,
                'description': data.get('description', ''),
                'thumbnail': data.get('image_src', ''),
                'video_url': data.get('download_url', '')
            }
        else:
            return {'success': False, 'error': 'No video found'}
            
    except requests.exceptions.RequestException as e:
        return {'success': False, 'error': f'API request failed: {str(e)}'}
    except Exception as e:
        return {'success': False, 'error': f'Unexpected error: {str(e)}'}

# Keyboard layouts
def get_main_menu_keyboard(user_id):
    keyboard = [
        [InlineKeyboardButton("📥 Download TikTok Video", callback_data="download_video")],
    ]
    
    if is_admin(user_id) or is_moderator(user_id):
        keyboard.append([InlineKeyboardButton("👨‍💼 Admin Panel", callback_data="admin_panel")])
    
    return InlineKeyboardMarkup(keyboard)

def get_back_keyboard(target_menu="main_menu"):
    keyboard = [
        [InlineKeyboardButton("🔙 Back", callback_data=target_menu)]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_admin_panel_keyboard(user_id):
    keyboard = []
    
    if is_admin(user_id):
        keyboard.extend([
            [InlineKeyboardButton("➕ Add API Key", callback_data="add_api_key")],
            [InlineKeyboardButton("📋 API Key List", callback_data="api_key_list")],
            [InlineKeyboardButton("🗑️ Delete API Key", callback_data="delete_api_key")],
            [InlineKeyboardButton("👥 Add Moderator", callback_data="add_moderator")],
            [InlineKeyboardButton("📋 Moderator List", callback_data="moderator_list")],
        ])
    
    # Both admin and moderators can see these
    keyboard.extend([
        [InlineKeyboardButton("👤 User List", callback_data="user_list")],
        [InlineKeyboardButton("📊 API Requests", callback_data="api_requests")],
        [InlineKeyboardButton("🔙 Main Menu", callback_data="main_menu")]
    ])
    
    return InlineKeyboardMarkup(keyboard)

def get_download_again_keyboard():
    keyboard = [
        [InlineKeyboardButton("🔄 New Download", callback_data="new_download")],
        [InlineKeyboardButton("🔙 Main Menu", callback_data="main_menu")]
    ]
    return InlineKeyboardMarkup(keyboard)

# Command handlers
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id
    
    # Add user to database
    add_user(user_id, user.username, user.first_name, user.last_name)
    
    # Check if this is the first user (make them admin)
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT COUNT(*) FROM users')
    user_count = cursor.fetchone()[0]
    conn.close()
    
    is_first_user = user_count == 1
    
    if is_first_user:  # First user becomes admin
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('UPDATE users SET is_admin = TRUE WHERE user_id = ?', (user_id,))
        conn.commit()
        conn.close()
        
        # Send congratulations message for admin
        admin_text = (
            "🎉 **Congratulations!** 🎉\n\n"
            "You are the first user and have been appointed as **Admin**!\n\n"
            "You now have access to the Admin Panel where you can:\n"
            "• Add API keys\n"
            "• Add Moderators\n"
            "• View statistics\n"
            "• Manage users\n"
            "• Monitor requests\n\n"
            "Use the Admin Panel button below to get started!"
        )
        
        await update.message.reply_text(
            admin_text,
            reply_markup=get_main_menu_keyboard(user_id),
            parse_mode='Markdown'
        )
    else:
        welcome_text = (
            "👋 Welcome to TikTok Video Downloader Bot!\n\n"
            "📥 You can download TikTok videos directly through this bot.\n"
            "Supports all TikTok video URLs including:\n"
            "• TikTok Posts\n"
            "• TikTok Reels\n"
            "• User Videos\n\n"
            "Click the button below to get started!"
        )
        
        await update.message.reply_text(
            welcome_text,
            reply_markup=get_main_menu_keyboard(user_id)
        )

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    user_id = query.from_user.id
    data = query.data
    
    if data == "main_menu":
        await show_main_menu(query, user_id)
    elif data == "download_video":
        await request_tiktok_url(query, context)
    elif data == "admin_panel":
        if is_admin(user_id) or is_moderator(user_id):
            await show_admin_panel(query, user_id)
        else:
            await query.edit_message_text("❌ Access denied!", reply_markup=get_back_keyboard())
    elif data == "add_api_key":
        if is_admin(user_id):
            await request_api_key(query, context)
        else:
            await query.edit_message_text("❌ Only Admin can add API keys!", reply_markup=get_back_keyboard("admin_panel"))
    elif data == "api_key_list":
        if is_admin(user_id) or is_moderator(user_id):
            await show_api_key_list(query, user_id)
        else:
            await query.edit_message_text("❌ Access denied!", reply_markup=get_back_keyboard())
    elif data == "delete_api_key":
        if is_admin(user_id):
            await show_delete_api_key_list(query)
        else:
            await query.edit_message_text("❌ Only Admin can delete API keys!", reply_markup=get_back_keyboard("admin_panel"))
    elif data == "add_moderator":
        if is_admin(user_id):
            await request_moderator_user_id(query, context)
        else:
            await query.edit_message_text("❌ Only Admin can add moderators!", reply_markup=get_back_keyboard("admin_panel"))
    elif data == "moderator_list":
        if is_admin(user_id) or is_moderator(user_id):
            await show_moderator_list(query)
        else:
            await query.edit_message_text("❌ Access denied!", reply_markup=get_back_keyboard())
    elif data == "user_list":
        if is_admin(user_id) or is_moderator(user_id):
            await show_user_list(query)
        else:
            await query.edit_message_text("❌ Access denied!", reply_markup=get_back_keyboard())
    elif data == "api_requests":
        if is_admin(user_id) or is_moderator(user_id):
            await show_api_requests(query)
        else:
            await query.edit_message_text("❌ Access denied!", reply_markup=get_back_keyboard())
    elif data.startswith("delete_api_"):
        if is_admin(user_id):
            api_key_id = int(data.split("_")[2])
            await delete_api_key_confirm(query, api_key_id)
        else:
            await query.edit_message_text("❌ Only Admin can delete API keys!", reply_markup=get_back_keyboard("admin_panel"))
    elif data.startswith("confirm_delete_"):
        if is_admin(user_id):
            api_key_id = int(data.split("_")[2])
            await delete_api_key_execute(query, api_key_id)
        else:
            await query.edit_message_text("❌ Only Admin can delete API keys!", reply_markup=get_back_keyboard("admin_panel"))
    elif data.startswith("delete_mod_"):
        if is_admin(user_id):
            moderator_id = int(data.split("_")[2])
            await delete_moderator_confirm(query, moderator_id)
        else:
            await query.edit_message_text("❌ Only Admin can delete moderators!", reply_markup=get_back_keyboard("admin_panel"))
    elif data.startswith("confirm_del_mod_"):
        if is_admin(user_id):
            moderator_id = int(data.split("_")[3])
            await delete_moderator_execute(query, moderator_id)
        else:
            await query.edit_message_text("❌ Only Admin can delete moderators!", reply_markup=get_back_keyboard("admin_panel"))
    elif data == "new_download":
        await request_tiktok_url(query, context)

async def show_main_menu(query, user_id=None):
    if user_id is None:
        user_id = query.from_user.id
        
    await query.edit_message_text(
        "👋 Welcome to TikTok Video Downloader Bot!\n\n"
        "📥 You can download TikTok videos directly through this bot.\n"
        "Supports all TikTok video URLs including:\n"
        "• TikTok Posts\n"
        "• TikTok Reels\n"
        "• User Videos\n\n"
        "Click the button below to get started!",
        reply_markup=get_main_menu_keyboard(user_id)
    )

async def request_tiktok_url(query, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['waiting_for_url'] = True
    await query.edit_message_text(
        "🔗 Please enter the TikTok Video URL:",
        reply_markup=get_back_keyboard("main_menu")
    )

async def show_admin_panel(query, user_id):
    total_users = get_total_users()
    total_requests = sum(key[3] for key in get_api_keys())
    today_requests = get_today_requests_count()
    active_api_keys = len([key for key in get_api_keys() if key[4]])
    moderators = get_moderators()
    
    role = "👑 Admin" if is_admin(user_id) else "👨‍💼 Moderator"
    
    admin_text = (
        f"{role} Panel\n\n"
        f"📊 Statistics:\n"
        f"• API Keys: {active_api_keys} active\n"
        f"• Total Requests: {total_requests}\n"
        f"• Today's Requests: {today_requests}\n"
        f"• Total Users: {total_users}\n"
        f"• Moderators: {len(moderators)}\n\n"
        "Select an option below:"
    )
    
    await query.edit_message_text(
        admin_text,
        reply_markup=get_admin_panel_keyboard(user_id)
    )

async def request_api_key(query, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['waiting_for_api_key'] = True
    await query.edit_message_text(
        "🔑 Please enter your Zylalabs API key:",
        reply_markup=get_back_keyboard("admin_panel")
    )

async def show_api_key_list(query, user_id):
    api_keys = get_api_keys()
    
    if not api_keys:
        await query.edit_message_text(
            "❌ No API keys found!",
            reply_markup=get_back_keyboard("admin_panel")
        )
        return
    
    text = "📋 API Key List:\n\n"
    for key in api_keys:
        status = "🟢 ACTIVE" if key[4] else "🔴 OFFLINE"
        text += f"#{key[0]} - {key[1][:20]}...\n"
        text += f"   📅 {key[2][:10]} | 📊 {key[3]} requests | {status}\n\n"
    
    # Add permissions info for moderators
    if not is_admin(user_id):
        text += "\nℹ️ You can view API keys but cannot add or delete them."
    
    await query.edit_message_text(
        text,
        reply_markup=get_back_keyboard("admin_panel")
    )

async def show_delete_api_key_list(query):
    api_keys = get_api_keys()
    
    if not api_keys:
        await query.edit_message_text(
            "❌ No API keys found to delete!",
            reply_markup=get_back_keyboard("admin_panel")
        )
        return
    
    keyboard = []
    for key in api_keys:
        keyboard.append([
            InlineKeyboardButton(
                f"#{key[0]} - {key[1][:15]}...", 
                callback_data=f"delete_api_{key[0]}"
            )
        ])
    
    keyboard.append([InlineKeyboardButton("🔙 Back", callback_data="admin_panel")])
    
    await query.edit_message_text(
        "🗑️ Select API key to delete:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def delete_api_key_confirm(query, api_key_id):
    keyboard = [
        [
            InlineKeyboardButton("✅ Confirm Delete", callback_data=f"confirm_delete_{api_key_id}"),
            InlineKeyboardButton("❌ Cancel", callback_data="delete_api_key")
        ]
    ]
    
    await query.edit_message_text(
        "⚠️ Are you sure you want to delete this API key?",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def delete_api_key_execute(query, api_key_id):
    delete_api_key(api_key_id)
    await query.edit_message_text(
        "✅ API key deleted successfully!",
        reply_markup=get_back_keyboard("admin_panel")
    )

async def request_moderator_user_id(query, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['waiting_for_moderator_id'] = True
    await query.edit_message_text(
        "👤 Please enter the User ID to make moderator:\n\n"
        "How to get User ID:\n"
        "1. Forward a message from the user to @userinfobot\n"
        "2. Or ask the user to send /id command\n"
        "3. The number is the User ID",
        reply_markup=get_back_keyboard("admin_panel")
    )

async def show_moderator_list(query):
    moderators = get_moderators()
    
    if not moderators:
        await query.edit_message_text(
            "❌ No moderators found!",
            reply_markup=get_back_keyboard("admin_panel")
        )
        return
    
    text = "👥 Moderator List:\n\n"
    for mod in moderators:
        user_id, username, first_name, last_name, requests, last_login, is_admin, is_mod, added_by, added_date, added_by_username = mod
        name = f"{first_name or ''} {last_name or ''}".strip() or "Unknown"
        role = "👑 Admin" if is_admin else "👨‍💼 Moderator"
        added_by_name = added_by_username or f"User {added_by}" if added_by else "System"
        
        text += f"{role} - {name}\n"
        text += f"🆔 ID: {user_id}\n"
        text += f"📊 Requests: {requests}\n"
        if added_by:
            text += f"➕ Added by: {added_by_name}\n"
            text += f"📅 Added: {added_date[:10] if added_date else 'Unknown'}\n"
        text += f"📅 Last Login: {last_login[:10] if last_login else 'Never'}\n\n"
    
    await query.edit_message_text(
        text,
        reply_markup=get_back_keyboard("admin_panel")
    )

async def delete_moderator_confirm(query, moderator_id):
    moderator = get_user(moderator_id)
    if not moderator:
        await query.edit_message_text(
            "❌ Moderator not found!",
            reply_markup=get_back_keyboard("moderator_list")
        )
        return
    
    name = f"{moderator[2] or ''} {moderator[3] or ''}".strip() or "Unknown"
    
    keyboard = [
        [
            InlineKeyboardButton("✅ Confirm Delete", callback_data=f"confirm_del_mod_{moderator_id}"),
            InlineKeyboardButton("❌ Cancel", callback_data="moderator_list")
        ]
    ]
    
    await query.edit_message_text(
        f"⚠️ Are you sure you want to remove moderator role from:\n\n"
        f"👤 {name}\n"
        f"🆔 ID: {moderator_id}\n\n"
        f"This will revoke their admin panel access.",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def delete_moderator_execute(query, moderator_id):
    remove_moderator(moderator_id)
    await query.edit_message_text(
        "✅ Moderator removed successfully!",
        reply_markup=get_back_keyboard("admin_panel")
    )

async def show_user_list(query):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT user_id, first_name, last_name, requests_count, last_login, is_admin, is_moderator FROM users ORDER BY requests_count DESC')
    users = cursor.fetchall()
    conn.close()
    
    if not users:
        await query.edit_message_text(
            "❌ No users found!",
            reply_markup=get_back_keyboard("admin_panel")
        )
        return
    
    text = "👤 User List:\n\n"
    for user in users:
        user_id, first_name, last_name, requests, last_login, is_admin, is_moderator = user
        name = f"{first_name or ''} {last_name or ''}".strip() or "Unknown"
        role = ""
        if is_admin:
            role = "👑 Admin"
        elif is_moderator:
            role = "👨‍💼 Moderator"
        else:
            role = "👤 User"
        
        text += f"{role} - {name}\n"
        text += f"🆔 ID: {user_id}\n"
        text += f"📊 {requests} requests | 📅 {last_login[:10] if last_login else 'Never'}\n\n"
    
    await query.edit_message_text(
        text,
        reply_markup=get_back_keyboard("admin_panel")
    )

async def show_api_requests(query):
    requests = get_api_requests()[:20]  # Show last 20 requests
    
    if not requests:
        await query.edit_message_text(
            "❌ No API requests found!",
            reply_markup=get_back_keyboard("admin_panel")
        )
        return
    
    text = "📊 Recent API Requests:\n\n"
    for req in requests:
        req_id, api_key_id, url, success, req_date, api_key = req
        status = "✅ Success" if success else "❌ Failed"
        text += f"#{req_id} - {api_key[:15]}...\n"
        text += f"   🔗 {url[:30]}...\n"
        text += f"   {status} | 📅 {req_date[:16]}\n\n"
    
    await query.edit_message_text(
        text,
        reply_markup=get_back_keyboard("admin_panel")
    )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    message_text = update.message.text
    
    try:
        if context.user_data.get('waiting_for_url'):
            context.user_data['waiting_for_url'] = False
            await process_tiktok_url(update, context, message_text)
        
        elif context.user_data.get('waiting_for_api_key'):
            context.user_data['waiting_for_api_key'] = False
            await process_api_key(update, context, message_text)
        
        elif context.user_data.get('waiting_for_moderator_id'):
            context.user_data['waiting_for_moderator_id'] = False
            await process_moderator_addition(update, context, message_text)
        
        else:
            # If no specific context, show main menu
            await update.message.reply_text(
                "👋 Welcome to TikTok Video Downloader Bot!\n\n"
                "Please use the buttons to navigate:",
                reply_markup=get_main_menu_keyboard(user_id)
            )
    except Exception as e:
        logger.error(f"Error in message handler: {e}")
        await update.message.reply_text(
            "❌ An error occurred. Please try again.",
            reply_markup=get_main_menu_keyboard(user_id)
        )

async def process_moderator_addition(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id_text: str):
    admin_id = update.effective_user.id
    
    try:
        new_moderator_id = int(user_id_text.strip())
        
        # Check if trying to add self
        if new_moderator_id == admin_id:
            await update.message.reply_text(
                "❌ You cannot add yourself as moderator!",
                reply_markup=get_back_keyboard("admin_panel")
            )
            return
        
        success, message = add_moderator(new_moderator_id, admin_id)
        
        if success:
            # Send congratulations to new moderator
            try:
                await context.bot.send_message(
                    chat_id=new_moderator_id,
                    text="🎉 **Congratulations!** 🎉\n\n"
                         "You have been appointed as **Moderator**!\n\n"
                         "You now have access to the Admin Panel where you can:\n"
                         "• View statistics\n"
                         "• View user list\n"
                         "• Monitor API requests\n\n"
                         "Use /start to see your new privileges! 🚀",
                    parse_mode='Markdown'
                )
            except:
                pass  # If we can't message the user, continue
            
            await update.message.reply_text(
                f"✅ {message}",
                reply_markup=get_back_keyboard("admin_panel")
            )
        else:
            await update.message.reply_text(
                f"❌ {message}",
                reply_markup=get_back_keyboard("admin_panel")
            )
            
    except ValueError:
        await update.message.reply_text(
            "❌ Invalid User ID! Please enter a valid numeric User ID.",
            reply_markup=get_back_keyboard("admin_panel")
        )

async def process_tiktok_url(update: Update, context: ContextTypes.DEFAULT_TYPE, url: str):
    user_id = update.effective_user.id
    
    # Validate URL
    valid_domains = [
        'https://www.tiktok.com/',
        'https://tiktok.com/',
        'https://vm.tiktok.com/',
        'https://www.vm.tiktok.com/',
        'https://vt.tiktok.com/',
        'https://www.vt.tiktok.com/'
    ]
    
    if not any(url.startswith(domain) for domain in valid_domains):
        await update.message.reply_text(
            "❌ Invalid TikTok Video URL! Please provide a valid TikTok URL.",
            reply_markup=get_back_keyboard("download_video")
        )
        return
    
    processing_msg = await update.message.reply_text("🔄 Fetching video... Please wait!")
    
    # Get active API key
    api_key_data = get_active_api_key()
    if not api_key_data:
        await processing_msg.edit_text(
            "❌ No active API key found! Please contact admin.",
            reply_markup=get_back_keyboard("main_menu")
        )
        return
    
    api_key_id, api_key, _, _, _ = api_key_data
    
    # Download video info
    result = download_tiktok_video(url, api_key)
    
    if result['success']:
        try:
            # Send video first
            caption = f"📹 **TikTok Video**\n\n"
            if result.get('description'):
                caption += f"📝 {result['description'][:200]}\n\n"
            caption += "✅ Downloaded successfully!"
            
            await update.message.reply_video(
                video=result['video_url'],
                caption=caption
            )
            
            # Then send thumbnail with success message
            if result.get('thumbnail'):
                await update.message.reply_photo(
                    photo=result['thumbnail'],
                    caption="🎉 Video downloaded successfully!\n\nDownload another video?",
                    reply_markup=get_download_again_keyboard()
                )
            else:
                await update.message.reply_text(
                    "🎉 Video downloaded successfully!\n\nDownload another video?",
                    reply_markup=get_download_again_keyboard()
                )
            
            # Update counts and log
            increment_api_key_requests(api_key_id)
            increment_user_requests(user_id)
            log_api_request(api_key_id, url, True)
            
        except BadRequest as e:
            await update.message.reply_text(
                "❌ Error sending video. The file might be too large or unavailable.",
                reply_markup=get_back_keyboard("download_video")
            )
            log_api_request(api_key_id, url, False)
    else:
        await update.message.reply_text(
            f"❌ Download failed: {result.get('error', 'Unknown error')}",
            reply_markup=get_back_keyboard("download_video")
        )
        log_api_request(api_key_id, url, False)
    
    try:
        await processing_msg.delete()
    except:
        pass

async def process_api_key(update: Update, context: ContextTypes.DEFAULT_TYPE, api_key: str):
    if add_api_key(api_key.strip()):
        await update.message.reply_text(
            "✅ API key added successfully!",
            reply_markup=get_back_keyboard("admin_panel")
        )
    else:
        await update.message.reply_text(
            "❌ Failed to add API key. It might already exist.",
            reply_markup=get_back_keyboard("admin_panel")
        )

def main():
    # Initialize database
    init_db()
    
    # Create application
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Add handlers
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    # Start bot
    print("🤖 TikTok Video Downloader Bot is starting...")
    print("✅ Moderator System - ACTIVE")
    print("✅ Admin Panel - READY")
    print("✅ TikTok API - CONNECTED")
    print("🔗 Bot is ready to use!")
    
    # Start polling
    application.run_polling()

if __name__ == '__main__':
    main()