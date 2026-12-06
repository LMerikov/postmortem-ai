"""
Enmascara secretos antes de que los logs lleguen al modelo, a la caché o a la base.

Es de mejor esfuerzo: reconoce formatos habituales, no cualquier secreto posible.
No cubre datos personales (correos, IPs, nombres).

Los patrones evitan cuantificadores anidados: la entrada viene de fuera.
"""
import re

MASK = "[REDACTED]"

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----.*?(?:-----END [A-Z ]{0,30}PRIVATE KEY-----|\Z)",
    re.DOTALL,
)

# Credenciales con forma reconocible, aparezcan donde aparezcan.
_KNOWN_TOKENS = [
    re.compile(pattern) for pattern in (
        r"\beyJ[A-Za-z0-9_-]{5,2000}\.eyJ[A-Za-z0-9_-]{5,4000}\.[A-Za-z0-9_-]*",  # JWT
        r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",               # AWS access key id
        r"\bgh[pousr]_[A-Za-z0-9]{20,}",                # GitHub
        r"\bgithub_pat_[A-Za-z0-9_]{20,}",
        r"\bsk-[A-Za-z0-9_-]{20,}",                     # OpenAI, Anthropic
        r"\bgsk_[A-Za-z0-9]{20,}",                      # Groq
        r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}",      # Stripe
        r"\bxox[abprs]-[A-Za-z0-9-]{10,}",              # Slack
        r"\bAIza[0-9A-Za-z_-]{35}",                     # Google
    )
]

# En estos, el grupo 1 se conserva y lo que sigue se enmascara.
_AFTER_PREFIX = [
    re.compile(pattern, re.IGNORECASE) for pattern in (
        # Authorization: Bearer xxx / Basic xxx / xxx
        r"(\bauthorization[\"']?[ \t]{0,5}[:=][ \t]{0,5}[\"']?(?:(?:bearer|basic|token|apikey)[ \t]{1,5})?)"
        # el esquema solo no es el secreto: sin esto, una segunda pasada lo enmascara
        r"(?!(?:bearer|basic|token|apikey)[ \t])[^\s\"',;\[]+",
        # "Bearer xxx" suelto. Exige un dígito para no tocar frases como "bearer authentication".
        r"(\bbearer[ \t]{1,5})(?=[A-Za-z._~+/=-]{0,200}\d)[A-Za-z0-9._~+/=-]{12,}",
        # Cookie / Set-Cookie: toda la línea
        r"(\b(?:set-)?cookie:[ \t]{0,5})[^\r\n\[]+",
        # --password xxx
        r"(--(?:password|passwd|token|secret|api-key)[ \t]{1,5})[^\s\[-][^\s]*",
    )
]

# usuario:CONTRASEÑA@host en URLs y cadenas de conexión
_URL_PASSWORD = re.compile(r"(://[^\s/:@\"']{0,200}:)[^\s/\"']{1,500}(?=@)")

# password=xxx, "api_key": "xxx", AWS_SECRET_ACCESS_KEY=xxx, PGPASSWORD=xxx ...
_ASSIGNMENT = re.compile(
    r"((?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|secret[_-]?key|private[_-]?key)"
    r"[\"']?[ \t]{0,5}(?:=>|[:=])[ \t]{0,5})"
    r"(\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s,;&\"'<>(){}\[\]]+)",
    re.IGNORECASE,
)

_NOT_SECRETS = {"", "null", "none", "nil", "true", "false", "undefined"}


def _mask_assignment(match: re.Match) -> str:
    prefix, value = match.group(1), match.group(2)
    quote = value[0] if value[0] in "\"'" else ""
    inner = value[1:-1] if quote else value
    if inner.lower() in _NOT_SECRETS or MASK in inner or set(inner) == {"*"}:
        return match.group(0)
    return f"{prefix}{quote}{MASK}{quote}"


def redact_secrets(text: str) -> str:
    """Devuelve el texto con los secretos reconocidos sustituidos por [REDACTED]."""
    text = _PRIVATE_KEY.sub(MASK, text)
    for pattern in _AFTER_PREFIX:
        text = pattern.sub(lambda m: m.group(1) + MASK, text)
    text = _URL_PASSWORD.sub(lambda m: m.group(1) + MASK, text)
    for pattern in _KNOWN_TOKENS:
        text = pattern.sub(MASK, text)
    return _ASSIGNMENT.sub(_mask_assignment, text)
