import re

from services.log_reduction import reduce_log

# Tope cuando el proveedor no impone uno menor (Anthropic, Groq sin límite por minuto).
DEFAULT_MAX_CHARS = 12000


def detect_format(content: str) -> str:
    """Detect log format: syslog, json, stacktrace, or text."""
    content_lower = content.lower()
    if re.search(r'^\s*\{', content, re.MULTILINE) and '"level"' in content_lower:
        return "json"
    if re.search(r'(traceback|at \w+\.\w+\(|exception in thread|caused by:)', content_lower):
        return "stacktrace"
    if re.search(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}', content):
        return "syslog"
    return "text"


def preprocess(content: str, max_chars: int = DEFAULT_MAX_CHARS) -> dict:
    """Pre-process log content and return enriched metadata.

    `content` queda reducido a `max_chars` (ver services/log_reduction.py) y `reduction`
    resume lo que se quitó, o es None si el log cabía entero."""
    fmt = detect_format(content)
    truncated, reduction = reduce_log(content, max_chars)

    timestamps = re.findall(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}', truncated)
    error_count = len(re.findall(r'\b(ERROR|FATAL|CRITICAL)\b', truncated, re.IGNORECASE))
    warn_count = len(re.findall(r'\b(WARN|WARNING)\b', truncated, re.IGNORECASE))
    services = list(set(re.findall(r'service[:\s]+([a-z0-9_-]+)', truncated, re.IGNORECASE)))

    return {
        "content": truncated,
        "format": fmt,
        "timestamps": timestamps[:5],
        "error_count": error_count,
        "warn_count": warn_count,
        "services": services[:10],
        "original_length": len(content),
        "reduction": reduction,
    }
