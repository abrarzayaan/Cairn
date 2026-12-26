import os
from pathlib import Path
from urllib.parse import unquote, urlparse

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
REPO_DIR = BASE_DIR.parent

# Load .env file from project root if present
_env_file = REPO_DIR / ".env"
if _env_file.exists():
    load_dotenv(_env_file)

SECRET_KEY = os.environ.get("SECRET_KEY", "insecure-placeholder-key-for-building")
DEBUG = False

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if h.strip()
]

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "CSRF_TRUSTED_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8000,http://127.0.0.1:8000",
    ).split(",")
    if origin.strip()
]

# Reverse-proxy awareness (Caddy / Cloudflare / Next.js rewrites) so OAuth redirect_uri matches public origin
USE_X_FORWARDED_HOST = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
ACCOUNT_DEFAULT_HTTP_PROTOCOL = os.environ.get("ACCOUNT_DEFAULT_HTTP_PROTOCOL", "http")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    # Third-party
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.github",
    "django_otp",
    "django_otp.plugins.otp_totp",
    # Local apps
    "apps.accounts.apps.AccountsConfig",
    "apps.notes.apps.NotesConfig",
    "apps.moderation.apps.ModerationConfig",
    "apps.core.apps.CoreConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
DATA_UPLOAD_MAX_MEMORY_SIZE = 1048576  # 1 MB

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "apps" / "accounts" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

ASGI_APPLICATION = "config.asgi.application"
WSGI_APPLICATION = "config.wsgi.application"

AUTH_USER_MODEL = "accounts.User"


def _is_redis_reachable(url: str) -> bool:
    if not url:
        return False
    try:
        import redis as redis_lib

        client = redis_lib.Redis.from_url(
            url,
            socket_connect_timeout=0.3,
            socket_timeout=0.3,
        )
        client.ping()
        return True
    except Exception:
        return False


# Database parsing helper
def parse_db_url(url: str):
    parsed = urlparse(url)
    engine_map = {
        "postgres": "django.db.backends.postgresql",
        "postgresql": "django.db.backends.postgresql",
        "sqlite": "django.db.backends.sqlite3",
    }
    engine = engine_map.get(parsed.scheme, "django.db.backends.postgresql")
    if parsed.scheme == "sqlite":
        db_name = parsed.path.lstrip("/")
        if not db_name or db_name == ":memory:":
            name = ":memory:"
        else:
            name = str(BASE_DIR / db_name)
        return {
            "ENGINE": engine,
            "NAME": name,
            "CONN_MAX_AGE": 0,
        }

    use_pgbouncer = os.environ.get("USE_PGBOUNCER", "0") == "1"
    conn_max_age = 0 if use_pgbouncer else int(os.environ.get("DJANGO_CONN_MAX_AGE", "60"))
    cfg = {
        "ENGINE": engine,
        "NAME": parsed.path.lstrip("/"),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "",
        "PORT": parsed.port or "",
        "CONN_MAX_AGE": conn_max_age,
        "CONN_HEALTH_CHECKS": True,
    }
    if use_pgbouncer:
        cfg["DISABLE_SERVER_SIDE_CURSORS"] = True
    return cfg


DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://cairn:cairn@localhost:5432/cairn")
DATABASES = {"default": parse_db_url(DATABASE_URL)}

REPLICA_DATABASE_URL = os.environ.get("REPLICA_DATABASE_URL", "").strip()
if REPLICA_DATABASE_URL:
    DATABASES["replica"] = parse_db_url(REPLICA_DATABASE_URL)
    DATABASE_ROUTERS = ["config.db_router.PrimaryReplicaRouter"]

METRICS_TOKEN = os.environ.get("METRICS_TOKEN", "").strip()

REDIS_URL = os.environ.get("REDIS_URL", "").strip()
if os.environ.get("FORCE_REDIS_CACHE") == "1" or _is_redis_reachable(REDIS_URL):
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": "cairn",
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "cairn-local",
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = []
STATIC_ROOT = BASE_DIR / "staticfiles"

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Sites
SITE_ID = 1

# Sessions (cached_db avoids per-request DB session lookup while staying durable)
SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"
SESSION_COOKIE_AGE = 14 * 24 * 60 * 60  # 14 days
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_SAVE_EVERY_REQUEST = True

# Scale & proxy hardening
MAX_NOTE_REVISIONS = max(1, int(os.environ.get("MAX_NOTE_REVISIONS", "30")))
TRUSTED_PROXY_IPS = [
    p.strip()
    for p in os.environ.get(
        "TRUSTED_PROXY_IPS",
        "127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16",
    ).split(",")
    if p.strip()
]

# Allauth / GitHub (OAuth 2.1 hardened: POST+CSRF only, PKCE S256, zero-scope public profile, no token storage)
SOCIALACCOUNT_STORE_TOKENS = False
SOCIALACCOUNT_LOGIN_ON_GET = False
ACCOUNT_LOGIN_METHODS = {"username"}
ACCOUNT_SIGNUP_FIELDS = ["username*"]
ACCOUNT_USER_MODEL_EMAIL_FIELD = None
ACCOUNT_EMAIL_VERIFICATION = "none"
SOCIALACCOUNT_AUTO_SIGNUP = True
ACCOUNT_ADAPTER = "apps.accounts.adapters.CustomAccountAdapter"
SOCIALACCOUNT_ADAPTER = "apps.accounts.adapters.CustomSocialAccountAdapter"
ACCOUNT_LOGOUT_ON_GET = False
LOGIN_REDIRECT_URL = os.environ.get("LOGIN_REDIRECT_URL", "/")
LOGOUT_REDIRECT_URL = os.environ.get("LOGOUT_REDIRECT_URL", "/login")
ACCOUNT_LOGOUT_REDIRECT_URL = LOGOUT_REDIRECT_URL

# GitHub OAuth credentials
GITHUB_CLIENT_ID = os.environ.get("GITHUB_CLIENT_ID", "").strip()
GITHUB_CLIENT_SECRET = os.environ.get("GITHUB_CLIENT_SECRET", "").strip()

SOCIALACCOUNT_PROVIDERS = {
    "github": {
        # Empty scope = GitHub "Public data only" (zero repo, email, or private profile access)
        "SCOPE": [],
        "OAUTH_PKCE_ENABLED": True,
        "APP": {
            "client_id": GITHUB_CLIENT_ID,
            "secret": GITHUB_CLIENT_SECRET,
            "key": "",
        },
    }
}

ADMIN_PATH = os.environ.get("ADMIN_PATH", "admin/").strip("/")
