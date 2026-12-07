import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
    CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6")
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-change-in-prod")
    DATABASE_PATH = os.getenv("DATABASE_PATH", "postmortems.db")
    DATABASE_URL = os.getenv("DATABASE_URL", "")  # PostgreSQL en producción
    GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")   # Groq — ultra-rápido (primario)
    GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    # Tokens por minuto del plan de Groq (gratis: 8000). 0 desactiva el ajuste.
    GROQ_TPM_LIMIT = int(os.getenv("GROQ_TPM_LIMIT", "8000"))
    # Segundo modelo de Groq si el principal llega a su límite. En el plan gratuito
    # cada modelo tiene su propio cupo, así que esto duplica la capacidad. "" lo desactiva.
    GROQ_FALLBACK_MODEL = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")
    CACHE_TTL_HOURS = int(os.getenv("CACHE_TTL_HOURS", "24"))
    MAX_LOG_TOKENS = int(os.getenv("MAX_LOG_TOKENS", "4000"))
    DEBUG = os.getenv("FLASK_ENV", "production") == "development"
    # Demo pública: solo analiza los incidentes de ejemplo, sin llamar al modelo.
    DEMO_MODE = os.getenv("DEMO_MODE", "").strip().lower() in ("1", "true", "yes")
    # Orígenes de otros dominios que pueden llamar a la API. La app servida por el
    # propio backend (Docker, Render, Nginx) es del mismo origen y no lo necesita.
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
        if origin.strip()
    ]
    SECURITY_HEADERS = {
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Content-Security-Policy": (
            "default-src 'self'; "
            "base-uri 'self'; "
            "connect-src 'self'; "
            "font-src 'self' data:; "
            "img-src 'self' data: blob:; "
            "object-src 'none'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "frame-ancestors 'none'; "
            "form-action 'self'"
        ),
    }
