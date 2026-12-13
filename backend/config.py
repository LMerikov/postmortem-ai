import os
from dotenv import load_dotenv

load_dotenv()


def _env_first(*names: str, default: str = "") -> str:
    """First non-empty env var among `names`, stripped."""
    for name in names:
        value = (os.getenv(name) or "").strip()
        if value:
            return value
    return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name) or default)
    except (TypeError, ValueError):
        return default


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
    # Modelo local/autohospedado compatible con la API de OpenAI (Ollama, llama.cpp,
    # LM Studio, vLLM...). Configurado (base URL + modelo) es el único proveedor:
    # Groq y Anthropic quedan fuera de la cadena para que los logs no salgan de la red.
    # OPENAI_BASE_URL / OPENAI_MODEL / OPENAI_API_KEY se aceptan como alias.
    OPENAI_COMPATIBLE_BASE_URL = _env_first("OPENAI_COMPATIBLE_BASE_URL", "OPENAI_BASE_URL")
    OPENAI_COMPATIBLE_MODEL = _env_first("OPENAI_COMPATIBLE_MODEL", "OPENAI_MODEL")
    OPENAI_COMPATIBLE_API_KEY = _env_first("OPENAI_COMPATIBLE_API_KEY", "OPENAI_API_KEY")
    OPENAI_COMPATIBLE_TIMEOUT = _env_int("OPENAI_COMPATIBLE_TIMEOUT", 120)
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
