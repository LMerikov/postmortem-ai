"""Provider factory: Groq (primario, rápido) → Anthropic (fallback confiable).

Si hay un modelo OpenAI-compatible configurado (base URL + modelo), es el
único proveedor de la cadena: ni Groq ni Anthropic reciben los logs. Así,
apuntar a un modelo local garantiza que el análisis no sale de la red.
"""
import os
import sys
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
from config import Config
from .anthropic_provider import AnthropicProvider
from .groq_provider import GroqProvider
from .openai_compatible_provider import OpenAICompatibleProvider
from .base import LLMProvider

_NO_PROVIDERS = (
    "No LLM providers disponibles. Configura GROQ_API_KEY, ANTHROPIC_API_KEY "
    "o un modelo local con OPENAI_COMPATIBLE_BASE_URL y OPENAI_COMPATIBLE_MODEL."
)


class ProviderFactory:
    """
    Factory para instanciar y cachear providers LLM.
    Prioridad: modelo local OpenAI-compatible (exclusivo, si está configurado)
    → Groq (rápido/gratis) → Anthropic (confiable fallback)
    """

    _providers_cache: dict = {}
    _primary_name: Optional[str] = None

    @classmethod
    def openai_compatible_configured(cls) -> bool:
        return bool(Config.OPENAI_COMPATIBLE_BASE_URL and Config.OPENAI_COMPATIBLE_MODEL)

    @classmethod
    def get_openai_compatible_provider(cls) -> OpenAICompatibleProvider:
        if 'openai-compatible' not in cls._providers_cache:
            cls._providers_cache['openai-compatible'] = OpenAICompatibleProvider(
                Config.OPENAI_COMPATIBLE_BASE_URL,
                model=Config.OPENAI_COMPATIBLE_MODEL,
                api_key=Config.OPENAI_COMPATIBLE_API_KEY,
                timeout=Config.OPENAI_COMPATIBLE_TIMEOUT,
            )
        return cls._providers_cache['openai-compatible']

    @classmethod
    def get_primary_provider(cls) -> LLMProvider:
        """Retorna el modelo local configurado, sino Groq, sino Anthropic."""
        if cls.openai_compatible_configured():
            cls._primary_name = 'openai-compatible'
            return cls.get_openai_compatible_provider()

        if Config.GROQ_API_KEY:
            if 'groq' not in cls._providers_cache:
                cls._providers_cache['groq'] = GroqProvider(
                    Config.GROQ_API_KEY, model=Config.GROQ_MODEL, tpm_limit=Config.GROQ_TPM_LIMIT
                )
            cls._primary_name = 'groq'
            return cls._providers_cache['groq']

        if Config.ANTHROPIC_API_KEY:
            cls._primary_name = 'anthropic'
            return cls.get_anthropic_provider()

        raise RuntimeError(_NO_PROVIDERS)

    @classmethod
    def get_fallback_provider(cls, exclude_name: str) -> Optional[LLMProvider]:
        """Fallback tras el primario. En modo local no hay fallback externo."""
        if cls.openai_compatible_configured():
            return None
        if exclude_name != 'anthropic' and Config.ANTHROPIC_API_KEY:
            return cls.get_anthropic_provider()
        return None

    @classmethod
    def get_provider_chain(cls) -> list[LLMProvider]:
        """Orden de intento: modelo local (exclusivo) o Groq → Groq 2º → Anthropic."""
        if cls.openai_compatible_configured():
            return [cls.get_openai_compatible_provider()]

        chain: list[LLMProvider] = []
        if Config.GROQ_API_KEY:
            models = [Config.GROQ_MODEL]
            if Config.GROQ_FALLBACK_MODEL and Config.GROQ_FALLBACK_MODEL != Config.GROQ_MODEL:
                models.append(Config.GROQ_FALLBACK_MODEL)
            for model in models:
                key = f"groq:{model}"
                if key not in cls._providers_cache:
                    cls._providers_cache[key] = GroqProvider(
                        Config.GROQ_API_KEY, model=model, tpm_limit=Config.GROQ_TPM_LIMIT
                    )
                chain.append(cls._providers_cache[key])
        if Config.ANTHROPIC_API_KEY:
            chain.append(cls.get_anthropic_provider())
        if not chain:
            raise RuntimeError(_NO_PROVIDERS)
        return chain

    @classmethod
    def get_anthropic_provider(cls) -> AnthropicProvider:
        """Retorna siempre el provider Anthropic."""
        if 'anthropic' not in cls._providers_cache:
            cls._providers_cache['anthropic'] = AnthropicProvider(
                Config.ANTHROPIC_API_KEY, model=Config.CLAUDE_MODEL
            )
        return cls._providers_cache['anthropic']

    @classmethod
    def reset_cache(cls):
        cls._providers_cache = {}
        cls._primary_name = None
