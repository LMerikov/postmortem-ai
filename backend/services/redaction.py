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

# Nombres de algoritmo o de codificación: "the token is HS256", "the body is UTF-8".
# No son secretos aunque lleven cifras, así que se dejan como están.
_FORMAT_NAMES = {
    "utf-8", "utf8", "utf-16", "utf16", "utf-32", "utf32", "ascii", "latin-1", "iso-8859-1",
    "base64", "base64url", "hex", "md5", "sha1", "sha-1", "sha256", "sha-256", "sha384",
    "sha512", "sha-512", "hs256", "hs384", "hs512", "rs256", "rs384", "rs512", "es256",
    "es384", "es512", "ps256", "ps384", "ps512", "ed25519", "aes-128", "aes-256", "aes128",
    "aes256", "aes-128-gcm", "chacha20", "tls1.2", "tls1.3", "tlsv1.2", "tlsv1.3",
    "iso-8601", "rfc3339", "pbkdf2", "bcrypt", "scrypt", "argon2", "uuid", "jwt",
}

# Palabras que describen el ESTADO de una credencial, no su valor: "the password is
# incorrect", "la clave: revisar el balanceador". Sin esta lista, enmascarar cualquier
# palabra suelta convertiría cada frase de log en un [REDACTED] (issue #84).
_PROSE_VALUES = {
    # inglés
    "incorrect", "invalid", "wrong", "missing", "required", "expired", "empty", "null", "none",
    "unknown", "hidden", "masked", "redacted", "blank", "unset", "valid", "checked", "verified",
    "rejected", "denied", "accepted", "changed", "rotated", "reset", "revoked", "configured",
    "disabled", "enabled", "supported", "unsupported", "strong", "weak", "short", "long",
    "available", "unavailable", "present", "absent", "blocked", "locked", "leaked", "exposed",
    "encrypted", "hashed", "salted", "stored", "loaded", "used", "unused", "ignored",
    "deprecated", "correct", "read", "passed", "taken", "sent", "kept", "held", "printed",
    "logged", "shown", "written", "given", "needed", "expected", "supposed", "called", "named",
    "known", "marked", "flagged", "refreshed", "renewed", "cached", "flushed", "cleared",
    # adverbios y auxiliares que suelen seguir a "is": "the token is still valid",
    # "the password is being rotated", "the secret is currently pending"
    "being", "still", "also", "just", "already", "currently", "about",
    "stale", "pending", "good",
    # español
    "incorrecta", "incorrecto", "correcta", "correcto", "inválida", "inválido", "invalida",
    "invalido", "requerida", "requerido", "expirada", "expirado", "caducada", "caducado",
    "rechazada", "rechazado", "aceptada", "aceptado", "vacía", "vacío", "vacia", "vacio",
    "corta", "corto", "cambiado", "cambiada", "rotada", "rotado", "configurada", "configurado",
    "deshabilitada", "habilitada", "oculta", "oculto", "revisar", "revisada", "revisado",
    "duplicada", "ilegible", "perdida", "perdido", "guardada", "guardado", "cargada", "cargado",
    "secreta", "nueva",
}

# Un verbo en gerundio o participio describe el ESTADO de la credencial, no su valor:
# "the token is expiring", "the password is being rotated", "the key is malformed",
# "la clave está cargada". Se tratan como `_PROSE_VALUES` sin listarlos uno a uno.
_STATE_SUFFIXES = ("ing", "ed", "ado", "ada", "ido", "ida")

# Secretos escritos en una frase, en inglés o español: "the password is xxx",
# "la clave de admin es xxx", "contraseña: xxx". El grupo 1 se conserva.
_FREE_TEXT = re.compile(
    r"(\b(?:password|passwd|passcode|secret(?:[ _-]key)?|token|api[ _-]?key|access[ _-]key|"
    r"contrase[ñn]a|clave(?:[ \t]{1,5}(?:secreta|de[ \t]{1,5}(?:acceso|api)))?)"
    # a quién pertenece: "for the admin user", "de la base de datos"
    r"(?:[ \t]{1,5}(?:for|of|de|del|para)(?:[ \t]{1,5}[\w.@-]{1,40}){1,4}?)?"
    r"(?:[ \t]{1,5}(?:is|was|es|era)\b[ \t]{0,5}:?|[ \t]{0,5}[:=])"
    r"[ \t]{0,5})"
    r"(\"[^\"\r\n]{1,200}\"|'[^'\r\n]{1,200}'|`[^`\r\n]{1,200}`|[^\s,;\"'`<>(){}\[\]]{1,200})",
    re.IGNORECASE,
)

# Sin comillas, se enmascara cualquier palabra suelta salvo las que describen el estado
# de la credencial (`_PROSE_VALUES`) o el formato (`_FORMAT_NAMES`). Antes solo se
# enmascaraba lo que llevaba cifras o símbolos, así que "la clave es hunter" pasaba de
# largo; ver issue #84.
def _mask_assignment(match: re.Match) -> str:
    prefix, value = match.group(1), match.group(2)
    quote = value[0] if value[0] in "\"'" else ""
    inner = value[1:-1] if quote else value
    if inner.lower() in _NOT_SECRETS or MASK in inner or set(inner) == {"*"}:
        return match.group(0)
    return f"{prefix}{quote}{MASK}{quote}"


def _mask_free_text(match: re.Match) -> str:
    prefix, value = match.group(1), match.group(2)
    if value[0] in "\"'`":
        inner = value[1:-1]
        if inner.lower() in _NOT_SECRETS or inner.lower() in _FORMAT_NAMES or MASK in inner:
            return match.group(0)
        return f"{prefix}{value[0]}{MASK}{value[0]}"
    core = value.rstrip(".:?!")  # la puntuación de la frase no es parte del secreto
    bare = core.lower()
    if len(core) < 4 or set(core) == {"*"}:
        return match.group(0)
    if bare in _NOT_SECRETS or bare in _FORMAT_NAMES or bare in _PROSE_VALUES:
        return match.group(0)
    # "malformed", "expiring", "rotated", "cargado": el sufijo dice que es un estado.
    if bare.endswith(_STATE_SUFFIXES):
        return match.group(0)
    return f"{prefix}{MASK}{value[len(core):]}"


def redact_secrets(text: str) -> str:
    """Devuelve el texto con los secretos reconocidos sustituidos por [REDACTED]."""
    text = _PRIVATE_KEY.sub(MASK, text)
    for pattern in _AFTER_PREFIX:
        text = pattern.sub(lambda m: m.group(1) + MASK, text)
    text = _URL_PASSWORD.sub(lambda m: m.group(1) + MASK, text)
    for pattern in _KNOWN_TOKENS:
        text = pattern.sub(MASK, text)
    text = _ASSIGNMENT.sub(_mask_assignment, text)
    return _FREE_TEXT.sub(_mask_free_text, text)
