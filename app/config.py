import os

from cryptography.fernet import Fernet

BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
fernet = Fernet(os.environ["ENCRYPTION_KEY"].encode())
SEED_LOGIN = os.getenv("JOURNAL_LOGIN")
SEED_PASSWORD = os.getenv("JOURNAL_PASSWORD")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()}
BASE = "https://journalka.top-academy.ru"
LOGIN_URL = os.getenv("JOURNAL_LOGIN_URL", f"{BASE}/api/auth/login")
LOGIN_FIELD = os.getenv("JOURNAL_LOGIN_FIELD", "username")
PASSWORD_FIELD = os.getenv("JOURNAL_PASSWORD_FIELD", "password")
CHECK_INTERVAL = 24 * 60 * 60
REFRESH_COOLDOWN = 60
DAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
EXAMS_TTL = 3 * 60 * 60
WIDGET_URL = os.getenv("WIDGET_URL", "").rstrip("/")
WIDGET_SECRET = os.getenv("WIDGET_SECRET", "")
WIDGET_PUBLIC_URL = os.getenv("WIDGET_PUBLIC_URL", "").rstrip("/") or WIDGET_URL
RATE_COUNT_PATH = os.getenv("RATE_COUNT_PATH", "/api/dashboard/startup/lesson-evaluations")
RATE_LIST_PATH = os.getenv("RATE_LIST_PATH", "/api/dashboard/lesson-evaluations")
RATE_SEND_PATH = os.getenv("RATE_SEND_PATH", "/api/dashboard/lesson-evaluations")
RATE_LANG = os.getenv("RATE_LANG", "")
RATE_POLL = int(os.getenv("RATE_POLL", "60"))
RATE_WINDOW = int(os.getenv("RATE_WINDOW", "7200"))
