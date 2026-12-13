"""
LLM Service — Phase 3: Multi-Provider (Groq primary, Anthropic fallback)
"""
import re
import json
import logging
from config import Config
from prompts.analyze import ANALYZE_USER_PROMPT, build_system_prompt
from services.log_parser import DEFAULT_MAX_CHARS, preprocess
from services.postmortem_shape import missing_required_fields, normalize_postmortem
from services.providers.factory import ProviderFactory

logger = logging.getLogger(__name__)

MARKDOWN_CODE_BLOCK_START = r"^```[a-z]*\n?"
MARKDOWN_CODE_BLOCK_END = r"\n?```$"


class RateLimitedError(Exception):
    """Todos los proveedores rechazaron la petición por límite de uso."""

    def __init__(self, retry_after: int):
        super().__init__(f"All LLM providers are rate limited; retry after {retry_after}s")
        self.retry_after = retry_after


class IncompletePostmortemError(ValueError):
    """The model answered 200 but without a title or any timeline/action items.

    Happens with a self-hosted model whose context window truncated the
    prompt (Ollama defaults to 4096 tokens): the reply is parseable JSON
    yet empty as a postmortem, so it must fail instead of being stored
    and shown as a successful analysis.
    """

    def __init__(self, missing):
        self.missing = list(missing)
        super().__init__(
            "Model returned an incomplete postmortem "
            f"(missing or empty required fields: {', '.join(self.missing)}). "
            "If this is a self-hosted/Ollama model, its context window may have "
            "truncated the prompt; raise it on the model server "
            "(e.g. OLLAMA_CONTEXT_LENGTH=16384 for Ollama) and retry."
        )


def _validated(postmortem):
    """Normalized postmortem, or raise IncompletePostmortemError when unusable."""
    normalized = normalize_postmortem(postmortem)
    missing = missing_required_fields(normalized)
    if missing:
        raise IncompletePostmortemError(missing)
    return normalized


def _call_llm(system: str, user: str, max_tokens: int = 4096) -> dict:
    """
    Recorre la cadena de proveedores hasta que uno responda:
    modelo local OpenAI-compatible (exclusivo si está configurado),
    o Groq principal → Groq secundario → Anthropic.
    Si todos fallan por límite de uso, lanza RateLimitedError con la espera mínima.
    Si el principal llegó a su límite y contestó otro, la respuesta lleva `_model_fallback`.
    """
    errors = []
    retry_afters = []
    primary_limited = False

    for index, provider in enumerate(ProviderFactory.get_provider_chain()):
        result = provider.call(system=system, user=user, max_tokens=max_tokens)

        if result['error'] is None:
            logger.info(f"LLM call OK via {result.get('provider','?')} ({getattr(provider, 'model', '')}) | "
                        f"tokens: {result.get('tokens_input',0)} in / {result.get('tokens_output',0)} out")
            content = result['content']
            if primary_limited and isinstance(content, dict):
                return {**content, "_model_fallback": True}
            return content

        logger.warning(f"Provider {provider.name} error: {result['error']}")
        errors.append(result['error'])
        if result.get('rate_limited'):
            retry_afters.append(result.get('retry_after', 60))
            primary_limited = primary_limited or index == 0

    if retry_afters and len(retry_afters) == len(errors):
        raise RateLimitedError(min(retry_afters))
    raise ValueError(f"All LLM providers failed: {' | '.join(errors)}")


def _log_char_budget(system: str) -> int:
    """Caracteres de log que caben en el plan del proveedor principal, con el prompt incluido."""
    try:
        provider = ProviderFactory.get_primary_provider()
        limit = provider.user_char_budget(system) if hasattr(provider, "user_char_budget") else None
    except Exception:  # sin proveedor configurado: se usa el tope por defecto
        limit = None
    if limit is None:
        return DEFAULT_MAX_CHARS
    overhead = len(ANALYZE_USER_PROMPT.format(user_input=""))
    return max(min(DEFAULT_MAX_CHARS, limit - overhead), 1000)


def _prepare(content: str, language: str) -> tuple[str, str, dict | None]:
    """(prompt del sistema, prompt del usuario, resumen del recorte del log o None)."""
    system_prompt = build_system_prompt(language)
    parsed = preprocess(content, _log_char_budget(system_prompt))
    return system_prompt, ANALYZE_USER_PROMPT.format(user_input=parsed["content"]), parsed["reduction"]


def _with_reduction(postmortem, reduction):
    """Añade `_input_reduction` para que la interfaz avise de que el modelo no vio el log entero."""
    if reduction and isinstance(postmortem, dict):
        return {**postmortem, "_input_reduction": reduction}
    return postmortem


def analyze_logs(content: str, language: str = "es") -> dict:
    """Analyze logs and return postmortem dict in `language` ("es"/"en"). Uses multi-provider (Phase 3)."""
    system_prompt, user_prompt, reduction = _prepare(content, language)
    raw = _call_llm(system_prompt, user_prompt)
    if isinstance(raw, str):
        clean = raw.strip()
        if clean.startswith("```"):
            clean = re.sub(MARKDOWN_CODE_BLOCK_START, "", clean)
            clean = re.sub(MARKDOWN_CODE_BLOCK_END, "", clean)
        raw = json.loads(clean)
    return _with_reduction(_validated(raw), reduction)


def analyze_logs_stream(content: str, language: str = "es"):
    """
    Generator que streamea desde el proveedor primario (Groq, el modelo local
    configurado o Anthropic). Si Groq falla → fallback a Anthropic; en modo
    local no hay fallback externo.
    """
    system_prompt, user_prompt, reduction = _prepare(content, language)

    provider = ProviderFactory.get_primary_provider()
    accumulated = ""
    error_msg = None

    try:
        for text in provider.stream(
            system=system_prompt,
            user=user_prompt,
            max_tokens=4096
        ):
            if text.startswith("error: "):
                error_msg = text[7:]
                break
            accumulated += text
            yield json.dumps({"chunk": text, "status": "generating"})
    except Exception as e:
        error_msg = str(e)
        logger.warning(f"Stream error from {provider.name}: {error_msg}")

    if error_msg and provider.name != "anthropic":
        # Modo local: nunca reenviar los logs a un proveedor externo si el
        # modelo local falla; la cadena ya es exclusiva (ver factory.py).
        if provider.name == "openai-compatible" or ProviderFactory.openai_compatible_configured():
            yield json.dumps({"status": "error", "message": error_msg})
            return
        logger.info("Switching to Anthropic fallback for streaming")
        yield json.dumps({"status": "restarting", "message": "Provider failed, switching to fallback..."})
        anthropic_provider = ProviderFactory.get_anthropic_provider()
        accumulated = ""
        try:
            for text in anthropic_provider.stream(
                system=system_prompt,
                user=user_prompt,
                max_tokens=4096
            ):
                accumulated += text
                yield json.dumps({"chunk": text, "status": "generating"})
        except Exception as e:
            yield json.dumps({"status": "error", "message": f"Fallback provider failed: {str(e)}"})
            return

    clean = accumulated.strip()
    if clean.startswith("```"):
        clean = re.sub(MARKDOWN_CODE_BLOCK_START, "", clean)
        clean = re.sub(MARKDOWN_CODE_BLOCK_END, "", clean)
    try:
        postmortem = _with_reduction(_validated(json.loads(clean)), reduction)
        yield json.dumps({"status": "complete", "postmortem": postmortem})
    except IncompletePostmortemError as e:
        yield json.dumps({"status": "error", "message": str(e)})
    except json.JSONDecodeError as e:
        yield json.dumps({"status": "error", "message": f"JSON parse error: {str(e)}"})
