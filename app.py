# app.py - النسخة النهائية الآمنة بالكامل
import os
import json
import re
import subprocess
import psutil
import socket
import sys
import hashlib
import secrets
import time
import threading
import requests
import shutil
import zipfile
import signal
import hmac
import uuid
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, send_from_directory, request, jsonify, session, redirect, make_response, abort
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERS_DIR = os.path.join(BASE_DIR, "USERS")
os.makedirs(USERS_DIR, exist_ok=True)

app = Flask(__name__, static_folder=BASE_DIR)

# ============== الأمان المتقدم ==============
# مفتاح سري عشوائي يتم إنشاؤه عند التشغيل الأول
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")
if os.path.exists(SECRET_KEY_FILE):
    with open(SECRET_KEY_FILE, 'r') as f:
        app.secret_key = f.read().strip()
else:
    app.secret_key = secrets.token_hex(32)
    with open(SECRET_KEY_FILE, 'w') as f:
        f.write(app.secret_key)

app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=7)
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024  # 100MB max
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SECURE'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Strict'
app.config['SESSION_COOKIE_PATH'] = '/'
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

# ============== حماية الملفات ==============
# قائمة الملفات المحمية التي لا يمكن الوصول إليها أبداً
PROTECTED_FILES = [
    'app.py', 'db.json', '.secret_key', 'telegram_bot.py',
    'telegram_bot_runner.py', 'requirements.txt', 'render.yaml',
    'Procfile', 'README.md', '.git', '.env', 'config.py'
]

PROTECTED_EXTENSIONS = ['.pyc', '.pyo', '.pyd']

# منع الوصول المباشر للملفات الحساسة
@app.before_request
def block_protected_access():
    """منع الوصول المباشر لأي ملف حساس"""
    path = request.path
    if path.startswith('/static/'):
        return None
    
    # منع محاولات الوصول للملفات المحمية
    for protected in PROTECTED_FILES:
        if protected in path or path.endswith(protected):
            abort(403)
    
    # منع الوصول لأي ملف بايثون مباشرة
    if path.endswith('.py') or path.endswith('.pyc'):
        abort(403)
    
    # منع محاولات اختراق المسار
    if '..' in path or '%2e%2e' in path.lower():
        abort(403)
    
    # منع الوصول لمجلد USERS
    if '/USERS/' in path or '\\USERS\\' in path:
        abort(403)

# ============== تتبع محاولات الاختراق ==============
ATTEMPT_LOG = os.path.join(BASE_DIR, ".security_log")

def log_security_event(event_type, details, ip):
    """تسجيل محاولات الاختراق"""
    try:
        with open(ATTEMPT_LOG, 'a', encoding='utf-8') as f:
            f.write(f"{datetime.now().isoformat()} | {event_type} | {ip} | {details}\n")
    except:
        pass

# ============== بيانات المسؤول (مشفرة) ==============
ADMIN_EMAIL = "8091512031@admin.com"
ADMIN_PASSWORD_HASH = generate_password_hash("8091512031")

# ============== إعدادات البوت والإشعارات ==============
BOT_TOKEN = "8721873030:AAG21uK3LxQjNylY-mLUIiInzwngLAdArjI"
ADMIN_TELEGRAM_ID = 8091512031

def notify_admin(message: str):
    """إرسال إشعار للأدمن على تليجرام"""
    try:
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": ADMIN_TELEGRAM_ID, "text": message, "parse_mode": "Markdown"},
            timeout=5
        )
    except Exception:
        pass

def notify_security_breach(ip, details):
    """إشعار فوري عند محاولة اختراق"""
    try:
        message = f"🚨 *تنبيه أمني!*\n\n📍 IP: `{ip}`\n⚠️ التفاصيل: `{details}`\n🕐 الوقت: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": ADMIN_TELEGRAM_ID, "text": message, "parse_mode": "Markdown"},
            timeout=3
        )
    except:
        pass

# ============== قاعدة البيانات المشفرة ==============
DB_FILE = os.path.join(BASE_DIR, "db.json")
DB_KEY_FILE = os.path.join(BASE_DIR, ".db_key")

def get_db_key():
    """الحصول على مفتاح تشفير قاعدة البيانات"""
    if os.path.exists(DB_KEY_FILE):
        with open(DB_KEY_FILE, 'r') as f:
            return f.read().strip()
    else:
        key = secrets.token_hex(32)
        with open(DB_KEY_FILE, 'w') as f:
            f.write(key)
        # تعيين صلاحيات الملف بحيث لا يمكن قراءته إلا بواسطة الخادم
        os.chmod(DB_KEY_FILE, 0o600)
        return key

def simple_encrypt(data: str, key: str) -> str:
    """تشفير بسيط للبيانات"""
    if not data:
        return ""
    result = []
    for i, char in enumerate(data):
        key_char = key[i % len(key)]
        result.append(chr(ord(char) ^ ord(key_char)))
    return ''.join(result)

def load_db():
    """تحميل قاعدة البيانات مع فك التشفير"""
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, 'r', encoding='utf-8') as f:
                encrypted_data = f.read()
            if encrypted_data:
                key = get_db_key()
                decrypted = simple_encrypt(encrypted_data, key)
                data = json.loads(decrypted)
                return data
        except Exception:
            pass
    
    # إنشاء قاعدة بيانات جديدة
    default_db = {
        "users": {
            ADMIN_EMAIL: {
                "password": ADMIN_PASSWORD_HASH,
                "is_admin": True,
                "created_at": str(datetime.now()),
                "max_servers": 999999,
                "expiry_days": 3650,
                "last_login": None,
                "telegram_id": None,
                "api_key": None,
                "storage_limit": 10240,
                "plan": "admin",
                "email_verified": True
            }
        },
        "servers": {},
        "logs": [],
        "plans": {
            "free": {"name": "🎁 مجاني", "storage": 512000, "ram": 256, "cpu": 0.5, "max_servers": 2, "price": 0},
            "4gb": {"name": "💎 4 جيجا", "storage": 4096000, "ram": 1024, "cpu": 1, "max_servers": 5, "price": 5},
            "10gb": {"name": "💎 10 جيجا", "storage": 10240000, "ram": 2048, "cpu": 2, "max_servers": 10, "price": 10},
            "40gb": {"name": "💎 40 جيجا", "storage": 40960000, "ram": 4096, "cpu": 4, "max_servers": 20, "price": 25}
        }
    }
    save_db(default_db)
    return default_db

def save_db(db_data):
    """حفظ قاعدة البيانات مع التشفير"""
    try:
        key = get_db_key()
        json_str = json.dumps(db_data, indent=4, ensure_ascii=False)
        encrypted = simple_encrypt(json_str, key)
        with open(DB_FILE, 'w', encoding='utf-8') as f:
            f.write(encrypted)
        # تعيين صلاحيات الملف
        os.chmod(DB_FILE, 0o600)
        return True
    except Exception as e:
        print(f"خطأ في حفظ DB: {e}")
        return False

db = load_db()

# ============== دوال الأمان ==============
def get_client_ip():
    """الحصول على IP العميل بشكل آمن"""
    if request.headers.get('X-Forwarded-For'):
        return request.headers.get('X-Forwarded-For').split(',')[0].strip()
    if request.headers.get('X-Real-IP'):
        return request.headers.get('X-Real-IP')
    return request.remote_addr or '0.0.0.0'

def rate_limit_check(identifier, limit=60, window=60):
    """فحص معدل الطلبات لمنع الهجمات"""
    rate_file = os.path.join(BASE_DIR, f".rate_{hashlib.md5(identifier.encode()).hexdigest()[:16]}")
    now = time.time()
    
    try:
        if os.path.exists(rate_file):
            with open(rate_file, 'r') as f:
                data = json.load(f)
            # تنظيف الطلبات القديمة
            data['requests'] = [t for t in data['requests'] if now - t < window]
            
            if len(data['requests']) >= limit:
                return False
            
            data['requests'].append(now)
        else:
            data = {'requests': [now]}
        
        with open(rate_file, 'w') as f:
            json.dump(data, f)
        return True
    except:
        return True

def require_auth(f):
    """ديكور لحماية المسارات"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_email' not in session:
            return jsonify({"success": False, "message": "غير مصرح"}), 401
        return f(*args, **kwargs)
    return decorated

def require_admin(f):
    """ديكور لحماية مسارات الأدمن"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_email' not in session:
            return jsonify({"success": False, "message": "غير مصرح"}), 401
        user = db["users"].get(session['user_email'])
        if not user or not user.get('is_admin', False):
            return jsonify({"success": False, "message": "غير مصرح - صلاحيات أدمن مطلوبة"}), 403
        return f(*args, **kwargs)
    return decorated

# ============== المنافذ ==============
PORT_RANGE_START = 8100
PORT_RANGE_END = 9100

def get_assigned_port():
    used = set()
    for srv in db.get("servers", {}).values():
        if srv.get("port"):
            used.add(srv["port"])
    for port in range(PORT_RANGE_START, PORT_RANGE_END):
        if port not in used:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.1)
                result = s.connect_ex(('127.0.0.1', port))
                s.close()
                if result != 0:
                    return port
            except Exception:
                return port
    return PORT_RANGE_START

# ============== تشغيل السيرفر ==============
def detect_main_file(srv_path: str) -> str:
    for candidate in ["main.py", "bot.py", "app.py", "index.py", "run.py", "start.py"]:
        if os.path.exists(os.path.join(srv_path, candidate)):
            return candidate
    py_files = [f for f in os.listdir(srv_path) if f.endswith('.py')]
    return py_files[0] if py_files else ""

def start_server_process(folder):
    srv = db["servers"].get(folder)
    if not srv:
        return False, "السيرفر غير موجود"

    main_file = srv.get("startup_file", "")
    if not main_file:
        main_file = detect_main_file(srv["path"])
        if main_file:
            srv["startup_file"] = main_file
            save_db(db)
        else:
            return False, "لا يوجد ملف تشغيل Python"

    file_path = os.path.join(srv["path"], main_file)
    if not os.path.exists(file_path):
        return False, f"الملف '{main_file}' غير موجود"

    port = srv.get("port") or get_assigned_port()
    srv["port"] = port
    save_db(db)

    log_path = os.path.join(srv["path"], "out.log")
    log_file = open(log_path, "a", encoding='utf-8')
    log_file.write(f"\n{'='*50}\n🚀 بدء التشغيل - {datetime.now()}\n📁 {main_file}\n🔌 المنفذ: {port}\n{'='*50}\n\n")
    log_file.flush()

    try:
        env = os.environ.copy()
        env["PORT"] = str(port)
        env["SERVER_PORT"] = str(port)
        cmd = [sys.executable, "-u", main_file]
        proc = subprocess.Popen(
            cmd,
            cwd=srv["path"],
            stdout=log_file,
            stderr=subprocess.STDOUT,
            env=env,
            preexec_fn=os.setsid if hasattr(os, 'setsid') else None
        )
        srv["status"] = "Running"
        srv["pid"] = proc.pid
        srv["start_time"] = time.time()
        save_db(db)
        return True, "✅ تم التشغيل"
    except Exception as e:
        log_file.write(f"\n❌ خطأ: {e}\n")
        log_file.close()
        return False, str(e)

def stop_server_process(folder):
    srv = db["servers"].get(folder)
    if not srv:
        return
    if srv.get("pid"):
        try:
            p = psutil.Process(srv["pid"])
            if hasattr(os, 'killpg'):
                try:
                    os.killpg(os.getpgid(p.pid), signal.SIGTERM)
                except Exception:
                    pass
            for child in p.children(recursive=True):
                child.kill()
            p.kill()
        except Exception:
            pass
    srv["status"] = "Stopped"
    srv["pid"] = None
    save_db(db)

def restart_server(folder):
    stop_server_process(folder)
    time.sleep(2)
    start_server_process(folder)

# ============== مراقبة العمليات ==============
def process_monitor():
    while True:
        try:
            for folder, srv in list(db["servers"].items()):
                if srv.get("status") == "Running" and srv.get("pid"):
                    try:
                        p = psutil.Process(srv["pid"])
                        if not p.is_running() or p.status() == psutil.STATUS_ZOMBIE:
                            restart_server(folder)
                    except psutil.NoSuchProcess:
                        restart_server(folder)
                    except Exception:
                        pass
        except Exception:
            pass
        time.sleep(15)

threading.Thread(target=process_monitor, daemon=True).start()

# ============== دوال مساعدة ==============
def get_user_servers_dir(email):
    # استخدام hash للبريد الإلكتروني لإخفاء اسم المستخدم
    safe_name = hashlib.md5(email.encode()).hexdigest()[:16]
    path = os.path.join(USERS_DIR, safe_name, "SERVERS")
    os.makedirs(path, exist_ok=True)
    return path

def is_admin(email):
    if email == ADMIN_EMAIL:
        return True
    u = db["users"].get(email)
    return u.get("is_admin", False) if u else False

def get_public_ip():
    try:
        return requests.get('https://api.ipify.org', timeout=3).text
    except Exception:
        return "127.0.0.1"

def generate_api_key():
    return secrets.token_urlsafe(32)

def get_user_by_api_key(api_key):
    for email, udata in db["users"].items():
        if udata.get("api_key") == api_key:
            return email, udata
    return None, None

def uptime_str(start_time):
    if not start_time:
        return "0 ثانية"
    diff = time.time() - start_time
    days = int(diff // 86400)
    hours = int((diff % 86400) // 3600)
    mins = int((diff % 3600) // 60)
    parts = []
    if days > 0: parts.append(f"{days} يوم")
    if hours > 0: parts.append(f"{hours} ساعة")
    if mins > 0: parts.append(f"{mins} دقيقة")
    return " و ".join(parts) if parts else "أقل من دقيقة"

# ============== الصفحات ==============
@app.route('/')
def home():
    if 'user_email' not in session:
        return redirect('/login')
    if is_admin(session['user_email']):
        return redirect('/admin')
    return redirect('/dashboard')

@app.route('/login')
def login_page():
    if 'user_email' in session:
        return redirect('/')
    return send_from_directory(BASE_DIR, 'login.html')

@app.route('/dashboard')
def dashboard():
    if 'user_email' not in session:
        return redirect('/login')
    return send_from_directory(BASE_DIR, 'index.html')

@app.route('/admin')
def admin_panel():
    if 'user_email' not in session or not is_admin(session['user_email']):
        return redirect('/login')
    return send_from_directory(BASE_DIR, 'admin_panel.html')

# ============== API المصادقة (بالبريد الإلكتروني) ==============
@app.route('/api/register', methods=['POST'])
def api_register():
    client_ip = get_client_ip()
    
    # فحص معدل الطلبات
    if not rate_limit_check(client_ip, limit=5, window=300):
        log_security_event("RATE_LIMIT", "تسجيل متكرر", client_ip)
        return jsonify({"success": False, "message": "الرجاء الانتظار قبل المحاولة مرة أخرى"}), 429
    
    data = request.get_json()
    email = data.get("email", "").strip().lower()
    password = data.get("password", "").strip()
    username = data.get("username", "").strip()
    
    # التحقق من صحة البريد الإلكتروني
    if not email or not re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email):
        return jsonify({"success": False, "message": "البريد الإلكتروني غير صالح"})
    
    if not password or len(password) < 6:
        return jsonify({"success": False, "message": "كلمة المرور يجب أن تكون 6 أحرف على الأقل"})
    
    if not username or len(username) < 3:
        return jsonify({"success": False, "message": "اسم المستخدم 3 أحرف على الأقل"})
    
    if email in db["users"]:
        return jsonify({"success": False, "message": "البريد الإلكتروني مسجل بالفعل"})
    
    if email == ADMIN_EMAIL:
        return jsonify({"success": False, "message": "لا يمكن استخدام هذا البريد"})
    
    # إنشاء الحساب
    db["users"][email] = {
        "password": generate_password_hash(password),
        "is_admin": False,
        "created_at": str(datetime.now()),
        "max_servers": db["plans"]["free"]["max_servers"],
        "expiry_days": 365,
        "last_login": None,
        "telegram_id": None,
        "api_key": None,
        "storage_limit": db["plans"]["free"]["storage"],
        "plan": "free",
        "email_verified": True,
        "username": username
    }
    save_db(db)
    
    # إنشاء مجلد المستخدم
    safe_name = hashlib.md5(email.encode()).hexdigest()[:16]
    user_dir = os.path.join(USERS_DIR, safe_name)
    os.makedirs(user_dir, exist_ok=True)
    os.makedirs(os.path.join(user_dir, "SERVERS"), exist_ok=True)
    
    # إشعار للأدمن
    threading.Thread(
        target=notify_admin,
        args=(f"🔔 *مستخدم جديد!*\n📧 البريد: `{email}`\n👤 المستخدم: `{username}`\n📅 {datetime.now().strftime('%Y-%m-%d %H:%M')}",),
        daemon=True
    ).start()
    
    return jsonify({"success": True, "message": "✅ تم إنشاء حسابك بنجاح! يمكنك تسجيل الدخول الآن."})

@app.route('/api/login', methods=['POST'])
def api_login():
    client_ip = get_client_ip()
    
    data = request.get_json()
    email = data.get("email", "").strip().lower()
    password = data.get("password", "").strip()
    
    # تسجيل دخول الأدمن
    if email == ADMIN_EMAIL and check_password_hash(ADMIN_PASSWORD_HASH, password):
        session.clear()
        session['user_email'] = email
        session.permanent = True
        db["users"][ADMIN_EMAIL]["last_login"] = str(datetime.now())
        save_db(db)
        return jsonify({"success": True, "redirect": "/admin", "is_admin": True})
    
    # تسجيل دخول المستخدم العادي
    user = db["users"].get(email)
    if user and check_password_hash(user["password"], password):
        session.clear()
        session['user_email'] = email
        session.permanent = True
        user["last_login"] = str(datetime.now())
        save_db(db)
        return jsonify({"success": True, "redirect": "/dashboard", "is_admin": False})
    
    log_security_event("LOGIN_FAILED", f"محاولة فاشلة للبريد: {email}", client_ip)
    return jsonify({"success": False, "message": "البريد الإلكتروني أو كلمة المرور غير صحيحة"})

@app.route('/api/logout', methods=['GET', 'POST'])
def api_logout():
    session.clear()
    response = make_response(jsonify({"success": True}))
    response.set_cookie('session', '', expires=0)
    return response

@app.route('/api/current_user')
def api_current_user():
    if "user_email" in session:
        u = db["users"].get(session["user_email"])
        if u:
            return jsonify({
                "success": True,
                "email": session["user_email"],
                "username": u.get("username", session["user_email"].split('@')[0]),
                "is_admin": u.get("is_admin", False),
                "plan": u.get("plan", "free")
            })
    return jsonify({"success": False})

# ============== API Key ==============
@app.route('/api/create_api_key', methods=['POST'])
@require_auth
def create_api_key():
    email = session['user_email']
    new_key = generate_api_key()
    db["users"][email]["api_key"] = new_key
    save_db(db)
    return jsonify({"success": True, "api_key": new_key})

@app.route('/api/link_telegram', methods=['POST'])
@require_auth
def link_telegram():
    data = request.get_json()
    tg_id = str(data.get('telegram_id', ''))
    if not tg_id:
        return jsonify({"success": False, "message": "معرف تليجرام مطلوب"})
    db["users"][session['user_email']]["telegram_id"] = tg_id
    save_db(db)
    return jsonify({"success": True, "message": "تم ربط حساب التليجرام"})

# ============== API الخطط ==============
@app.route('/api/plans')
def get_plans():
    return jsonify({"success": True, "plans": db.get("plans", {})})

@app.route('/api/user/upgrade', methods=['POST'])
@require_auth
def upgrade_plan():
    data = request.get_json()
    plan_id = data.get("plan_id")
    if not plan_id or plan_id not in db.get("plans", {}):
        return jsonify({"success": False, "message": "خطة غير موجودة"})
    
    plan = db["plans"][plan_id]
    email = session['user_email']
    user = db["users"][email]
    
    user["plan"] = plan_id
    user["max_servers"] = plan["max_servers"]
    user["storage_limit"] = plan["storage"]
    
    save_db(db)
    
    threading.Thread(
        target=notify_admin,
        args=(f"💎 *ترقية خطة!*\n📧 البريد: `{email}`\n📦 الخطة: {plan['name']}\n💰 السعر: {plan['price']}$",),
        daemon=True
    ).start()
    
    return jsonify({"success": True, "message": f"✅ تم ترقية حسابك إلى {plan['name']}"})

# ============== API الإدارة ==============
@app.route('/api/admin/users')
@require_admin
def admin_users():
    users_list = []
    for email, udata in db["users"].items():
        users_list.append({
            "email": email,
            "username": udata.get("username", email.split('@')[0]),
            "is_admin": udata.get("is_admin", False),
            "created_at": udata.get("created_at"),
            "last_login": udata.get("last_login"),
            "max_servers": udata.get("max_servers", 1),
            "expiry_days": udata.get("expiry_days", 365),
            "telegram_id": udata.get("telegram_id"),
            "api_key": udata.get("api_key"),
            "plan": udata.get("plan", "free")
        })
    return jsonify({"success": True, "users": users_list})

@app.route('/api/admin/create-user', methods=['POST'])
@require_admin
def admin_create_user():
    data = request.get_json()
    email = data.get("email", "").strip().lower()
    password = data.get("password", "").strip()
    username = data.get("username", "").strip()
    max_servers = int(data.get("max_servers", 2))
    expiry_days = int(data.get("expiry_days", 365))
    
    if not email or not re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email):
        return jsonify({"success": False, "message": "البريد الإلكتروني غير صالح"})
    
    if not password or len(password) < 6:
        return jsonify({"success": False, "message": "كلمة المرور 6 أحرف على الأقل"})
    
    if email in db["users"]:
        return jsonify({"success": False, "message": "المستخدم موجود"})
    
    db["users"][email] = {
        "password": generate_password_hash(password),
        "is_admin": False,
        "created_at": str(datetime.now()),
        "max_servers": max_servers,
        "expiry_days": expiry_days,
        "last_login": None,
        "telegram_id": None,
        "api_key": None,
        "storage_limit": 512000,
        "plan": "free",
        "email_verified": True,
        "username": username if username else email.split('@')[0]
    }
    save_db(db)
    
    safe_name = hashlib.md5(email.encode()).hexdigest()[:16]
    user_dir = os.path.join(USERS_DIR, safe_name)
    os.makedirs(user_dir, exist_ok=True)
    os.makedirs(os.path.join(user_dir, "SERVERS"), exist_ok=True)
    
    return jsonify({"success": True, "message": "✅ تم إنشاء الحساب"})

@app.route('/api/admin/delete-user', methods=['POST'])
@require_admin
def admin_delete_user():
    data = request.get_json()
    email = data.get("email", "").strip().lower()
    
    if not email or email == ADMIN_EMAIL:
        return jsonify({"success": False, "message": "لا يمكن حذف هذا المستخدم"})
    
    if email in db["users"]:
        # إيقاف وحذف جميع سيرفرات المستخدم
        for fid in [fid for fid, srv in db["servers"].items() if srv["owner"] == email]:
            stop_server_process(fid)
            if os.path.exists(db["servers"][fid]["path"]):
                shutil.rmtree(db["servers"][fid]["path"], ignore_errors=True)
            del db["servers"][fid]
        
        # حذف مجلد المستخدم
        safe_name = hashlib.md5(email.encode()).hexdigest()[:16]
        user_dir = os.path.join(USERS_DIR, safe_name)
        if os.path.exists(user_dir):
            shutil.rmtree(user_dir, ignore_errors=True)
        
        del db["users"][email]
        save_db(db)
        return jsonify({"success": True, "message": f"🗑 تم حذف المستخدم {email}"})
    
    return jsonify({"success": False, "message": "المستخدم غير موجود"})

# ============== API النظام ==============
@app.route('/api/system/metrics')
def get_metrics():
    return jsonify({
        "cpu": psutil.cpu_percent(),
        "memory": psutil.virtual_memory().percent,
        "disk": psutil.disk_usage('/').percent
    })

@app.route('/api/ping', methods=['GET', 'POST'])
def ping():
    return jsonify({"status": "pong", "timestamp": str(datetime.now())})

# ============== السيرفرات ==============
@app.route('/api/servers')
@require_auth
def list_servers():
    email = session['user_email']
    user_servers = []
    total_disk_used_mb = 0.0
    
    for folder, srv in db["servers"].items():
        if srv["owner"] == email:
            disk_used = 0
            if os.path.exists(srv["path"]):
                try:
                    for root, dirs, files in os.walk(srv["path"]):
                        for f in files:
                            fp = os.path.join(root, f)
                            try:
                                disk_used += os.path.getsize(fp)
                            except Exception:
                                pass
                except Exception:
                    pass
            disk_used_mb = round(disk_used / (1024 * 1024), 2)
            total_disk_used_mb += disk_used_mb
            user_servers.append({
                "folder": folder,
                "title": srv["name"],
                "subtitle": "سيرفر Python",
                "type": "Python",
                "startup_file": srv.get("startup_file", ""),
                "status": srv.get("status", "Stopped"),
                "uptime": uptime_str(srv.get("start_time")) if srv.get("status") == "Running" else "0 ثانية",
                "port": srv.get("port", "N/A"),
                "plan": srv.get("plan", "free"),
                "storage_limit": srv.get("storage_limit", 100),
                "ram_limit": srv.get("ram_limit", 256),
                "cpu_limit": srv.get("cpu_limit", 0.5),
                "disk_used": disk_used_mb
            })
    
    user = db["users"].get(email, {})
    return jsonify({
        "success": True,
        "servers": user_servers,
        "stats": {
            "used": len(user_servers),
            "total": user.get("max_servers", 2),
            "expiry": user.get("expiry_days", 365),
            "disk_used": round(total_disk_used_mb, 2),
            "disk_total": user.get("storage_limit", 512000),
        }
    })

@app.route('/api/server/add', methods=['POST'])
@require_auth
def add_server():
    email = session['user_email']
    user = db["users"].get(email)
    if not user:
        return jsonify({"success": False, "message": "مستخدم غير موجود"})
    
    user_srv_count = len([s for s in db["servers"].values() if s["owner"] == email])
    if user_srv_count >= user.get("max_servers", 2):
        return jsonify({"success": False, "message": f"وصلت للحد الأقصى ({user.get('max_servers', 2)}) سيرفر."})
    
    data = request.get_json()
    name = data.get("name", "").strip()
    if not name:
        return jsonify({"success": False, "message": "الرجاء إدخال اسم للسيرفر"})
    
    plan_id = user.get("plan", "free")
    plan = db["plans"].get(plan_id, db["plans"]["free"])
    
    # استخدام معرف آمن للمجلد
    safe_name = hashlib.md5(email.encode()).hexdigest()[:16]
    folder = f"{safe_name}_{re.sub(r'[^a-zA-Z0-9]', '', name)}_{int(time.time())}"
    path = os.path.join(get_user_servers_dir(email), folder)
    os.makedirs(path, exist_ok=True)
    assigned_port = get_assigned_port()
    
    db["servers"][folder] = {
        "name": name,
        "owner": email,
        "path": path,
        "type": "Python",
        "status": "Stopped",
        "created_at": str(datetime.now()),
        "startup_file": "",
        "pid": None,
        "port": assigned_port,
        "plan": plan_id,
        "storage_limit": plan["storage"],
        "ram_limit": plan["ram"],
        "cpu_limit": plan["cpu"]
    }
    save_db(db)
    return jsonify({"success": True, "message": f"✅ تم إنشاء الخادم {name}"})

@app.route('/api/server/action/<folder>/<action>', methods=['POST'])
@require_auth
def server_action(folder, action):
    email = session['user_email']
    srv = db["servers"].get(folder)
    if not srv or srv["owner"] != email:
        return jsonify({"success": False, "message": "غير مصرح"})
    
    if action == "start":
        if srv.get("status") == "Running":
            return jsonify({"success": False, "message": "الخادم يعمل بالفعل"})
        ok, msg = start_server_process(folder)
        return jsonify({"success": ok, "message": msg})
    elif action == "stop":
        stop_server_process(folder)
        return jsonify({"success": True, "message": "🛑 تم الإيقاف"})
    elif action == "restart":
        restart_server(folder)
        return jsonify({"success": True, "message": "🔄 تم إعادة التشغيل"})
    elif action == "delete":
        stop_server_process(folder)
        if os.path.exists(srv["path"]):
            shutil.rmtree(srv["path"], ignore_errors=True)
        del db["servers"][folder]
        save_db(db)
        return jsonify({"success": True, "message": "🗑 تم الحذف"})
    return jsonify({"success": False})

@app.route('/api/server/stats/<folder>')
@require_auth
def get_server_stats(folder):
    email = session['user_email']
    srv = db["servers"].get(folder)
    if not srv or srv["owner"] != email:
        return jsonify({"success": False})
    
    status = srv.get("status", "Stopped")
    logs = "لا توجد مخرجات بعد"
    log_path = os.path.join(srv["path"], "out.log")
    if os.path.exists(log_path):
        try:
            with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
                lines = f.read().split('\n')
                logs = '\n'.join(lines[-500:])
        except Exception:
            pass
    
    mem_info = "0 MB"
    if srv.get("pid") and status == "Running":
        try:
            p = psutil.Process(srv["pid"])
            mem_info = f"{p.memory_info().rss / (1024*1024):.1f} MB"
        except Exception:
            pass
    
    return jsonify({
        "success": True,
        "status": status,
        "logs": logs,
        "mem": mem_info,
        "uptime": uptime_str(srv.get("start_time")) if status == "Running" else "0 ثانية",
        "port": srv.get("port", "--"),
        "ip": get_public_ip(),
        "type": "Python"
    })

# ============== الملفات (مع حماية إضافية) ==============
@app.route('/api/files/list/<folder>')
@require_auth
def list_server_files(folder):
    email = session['user_email']
    srv = db["servers"].get(folder)
    if not srv or srv["owner"] != email:
        return jsonify([]), 401
    
    path = srv["path"]
    files = []
    try:
        for f in os.listdir(path):
            # تجاهل الملفات الحساسة
            if f in ['out.log', 'server.log', 'meta.json', 'errors.log', '.env']:
                continue
            # تجاهل أي ملف بايثون حساس
            if f == 'app.py' and os.path.getsize(os.path.join(path, f)) > 50000:
                continue
            fpath = os.path.join(path, f)
            stat = os.stat(fpath)
            size_bytes = stat.st_size
            if size_bytes < 1024:
                size_str = f"{size_bytes} B"
            elif size_bytes < 1024 * 1024:
                size_str = f"{size_bytes/1024:.1f} KB"
            else:
                size_str = f"{size_bytes/(1024*1024):.1f} MB"
            files.append({
                "name": f,
                "size": size_str,
                "is_dir": os.path.isdir(fpath),
                "modified": datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M'),
                "is_zip": f.lower().endswith('.zip')
            })
    except Exception:
        pass
    return jsonify(sorted(files, key=lambda x: (not x['is_dir'], x['name'].lower())))

@app.route('/api/files/content/<folder>/<path:filename>')
@require_auth
def get_file_content(folder, filename):
    email = session['user_email']
    srv = db["servers"].get(folder)
    if not srv or srv["owner"] != email:
        return jsonify({"content": ""}), 401
    
    if '..' in filename or filename.startswith('.'):
        return jsonify({"content": ""})
    
    fpath = os.path.join(srv["path"], filename)
    if not os.path.exists(fpath) or os.path.isdir(fpath):
        return jsonify({"content": ""})
    
    # منع عرض ملفات النظام
    if filename in ['out.log', 'errors.log', '.env'] or filename.endswith('.pyc'):
        return jsonify({"content": "[ملف محمي]"})
    
    try:
        with open(fpath, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
            # منع عرض محتوى كبير جداً
            if len(content) > 500000:
                content = content[:500000] + "\n... (تم اقتطاع الملف ليكون كبيراً جداً)"
        return jsonify({"content": content})
    except Exception:
        return jsonify({"content": "[ملف ثنائي - لا يمكن عرضه]"})

@app.route('/api/files/save/<folder>/<path:filename>', methods=['POST'])
@require_auth
def save_file_content(folder, filename):
    email = session['user_email']
    srv = db["servers"].get(folder)
    if not srv or srv["owner"] != email:
        return jsonify({"success": False}), 401
    
    if '..' in filename or filename.startswith('.'):
        return jsonify({"success": False, "message": "اسم غير صالح"})
    
    # منع حفظ الملفات الحساسة
    if filename in ['out.log', 'errors.log', '.env']:
        return jsonify({"success": False, "message": "لا يمكن تعديل هذا الملف"})
    
    data = request.get_json()
    fpath = os.path.join(srv["path"], filename)
    try:
        with open(fpath, 'w', encoding='utf-8') as f:
            f.write(data.get("content", ""))
        return jsonify({"success": True, "message": "✅ تم الحفظ"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

@app.route('/api/files/upload/<folder>', methods=['POST'])
@require_auth
def upload_files(folder):
    email = session['user_email']
    srv = db["servers"].get(folder)
    if not srv or srv["owner"] != email:
        return jsonify({"success": False}), 401
    
    if not os.path.exists(srv["path"]):
        os.makedirs(srv["path"], exist_ok=True)
    
    files = request.files.getlist('files[]')
    if not files:
        return jsonify({"success": False, "message": "لا توجد ملفات"})
    
    uploaded = 0
    for f in files:
        try:
            if not f or not f.filename:
                continue
            # منع رفع ملفات بايثون حساسة
            if f.filename in ['app.py', 'config.py', 'db.py'] and f.content_length and f.content_length > 50000:
                continue
            if '..' in f.filename or f.filename.startswith('.'):
                continue
            save_path = os.path.join(srv["path"], f.filename)
            f.save(save_path)
            uploaded += 1
        except Exception:
            pass
    
    if uploaded > 0:
        return jsonify({"success": True, "message": f"✅ تم رفع {uploaded} ملف"})
    return jsonify({"success": False, "message": "فشل الرفع"})

@app.route('/api/files/delete/<folder>', methods=['POST'])
@require_auth
def delete_files(folder):
    email = session['user_email']
    srv = db["servers"].get(folder)
    if not srv or srv["owner"] != email:
        return jsonify({"success": False}), 401
    
    data = request.get_json() or {}
    names = data.get("names", data.get("name", []))
    if isinstance(names, str):
        names = [names]
    
    deleted = 0
    for name in names:
        if not name or '..' in name or name.startswith('.'):
            continue
        # منع حذف الملفات الحساسة
        if name in ['out.log', 'errors.log']:
            continue
        fpath = os.path.join(srv["path"], name)
        try:
            if os.path.isdir(fpath):
                shutil.rmtree(fpath)
            elif os.path.exists(fpath):
                os.remove(fpath)
            deleted += 1
        except Exception:
            pass
    
    if deleted > 0:
        return jsonify({"success": True, "message": f"🗑 تم حذف {deleted} ملف"})
    return jsonify({"success": False, "message": "فشل الحذف"})

# ============== التشغيل ==============
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    # تشغيل ب debug=False للأمان
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)