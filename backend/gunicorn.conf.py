import os

# Render y otras plataformas indican el puerto en PORT; en el VPS es 5000.
bind = f"0.0.0.0:{os.getenv('PORT', '5000')}"
workers = int(os.getenv("WEB_CONCURRENCY", "2"))              # VPS 4GB: 2 workers × ~460MB = 920MB (deja RAM para Dokploy+OS)
worker_class = "sync"


def _env_int(name, default):
    try:
        return int(os.getenv(name) or default)
    except (TypeError, ValueError):
        return default


# LLM puede tardar 30-60s con Groq/Claude, y >120s con un modelo local en
# frío (un análisis en GPU M-series tardó ~105s y el arranque en frío pasó
# de 120s). El timeout del worker debe superar al del proveedor
# (OPENAI_COMPATIBLE_TIMEOUT) más un margen para verificar/guardar: si no,
# gunicorn mata el worker aunque el proveedor aún esté esperando respuesta.
# GUNICORN_TIMEOUT permite subir ese suelo sin tocar el proveedor.
timeout = max(_env_int("GUNICORN_TIMEOUT", 120),
              _env_int("OPENAI_COMPATIBLE_TIMEOUT", 120) + 30)
graceful_timeout = 30    # dar 30s para terminar requests activos antes de kill
keepalive = 5
accesslog = "-"
errorlog = "-"
loglevel = "info"
# NO usar preload_app=True — causa deadlock con flask-limiter memory storage (fork-lock issue)
# Restart workers periodicamente para prevenir memory leaks
max_requests = 500       # era 50 — health checks (6/min) agotaban esto en ~8 min
max_requests_jitter = 50
