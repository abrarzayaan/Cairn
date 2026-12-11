import socket

from .base import *

DEBUG = True
SECRET_KEY = os.environ.get("SECRET_KEY", "django-insecure-dev-key-cairn-development-only")

# Use simple static files storage in dev to avoid manifest errors before collectstatic
STORAGES["staticfiles"] = {
    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
}
WHITENOISE_USE_FINDERS = True

# Allow swagger / redoc docs in dev
ENABLE_API_DOCS = True


def _detect_local_lan_ips() -> set[str]:
    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                ips.add(ip)
    except OSError:
        pass
    return ips


# Allow Cloudflare Quick Tunnels & local network testing in dev mode only
_local_ips = _detect_local_lan_ips()
for _dev_host in (".trycloudflare.com", "0.0.0.0", *_local_ips):
    if _dev_host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_dev_host)

_local_origins = [
    origin for ip in _local_ips for origin in (f"http://{ip}:3000", f"http://{ip}:8000")
]
for _dev_origin in (
    "https://*.trycloudflare.com",
    "http://127.0.0.1:3000",
    "http://localhost:3000",
    *_local_origins,
):
    if _dev_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_dev_origin)
