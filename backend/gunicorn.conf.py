import os

# Render y otras plataformas indican el puerto en PORT; en el VPS es 5000.
bind = f"0.0.0.0:{os.getenv('PORT', '5000')}"
workers = int(os.getenv("WEB_CONCURRENCY", "2"))              # VPS 4GB: 2 workers × ~460MB = 920MB (deja RAM para Dokploy+OS)
worker_class = "sync"
timeout = 120            # LLM puede tardar 30-60s (Groq ~5s, Claude fallback ~30s + margen)
graceful_timeout = 30    # dar 30s para terminar requests activos antes de kill
keepalive = 5
accesslog = "-"
errorlog = "-"
loglevel = "info"
# NO usar preload_app=True — causa deadlock con flask-limiter memory storage (fork-lock issue)
# Restart workers periodicamente para prevenir memory leaks
max_requests = 500       # era 50 — health checks (6/min) agotaban esto en ~8 min
max_requests_jitter = 50
