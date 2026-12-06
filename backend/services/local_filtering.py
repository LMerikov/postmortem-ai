"""
Phase 1: Local Filtering & Triage
Filtra ruido y detecta severidad localmente antes de enviar a LLM.
Reduce 40-60% de tokens input y evita llamadas LLM para eventos triviales.
"""
import re


class LocalFilter:
    """Filtra ruido y detecta tipos de incidentes localmente."""

    PATTERNS_TO_STRIP = {
        'hashes': r'(?<![=\/\w])[a-f0-9]{32,64}(?![=\/\w])',  # MD5/SHA hashes
        'uuids': r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',
        'memory_addresses': r'0x[a-fA-F0-9]{4,16}',
        'timestamps_precise': r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}\.\d+',  # milisegundos
    }

    # Nivel de ruido escrito como en texto plano: [INFO], INFO: o INFO como palabra suelta
    # (separada por espacios, tabuladores o al principio o final de la línea).
    NOISE_LEVEL = re.compile(r'\[(?:INFO|DEBUG|TRACE)\]|(?<!\S)(?:INFO|DEBUG|TRACE)(?!\S)|\b(?:INFO|DEBUG|TRACE):')

    # Niveles que hay que conservar. Si uno aparece antes que el nivel de ruido,
    # el nivel de la línea es este y el "INFO" de después es parte del mensaje.
    SIGNAL_LEVEL = re.compile(r'\b(?:ERROR|WARN|WARNING|FATAL|CRITICAL)\b')

    # Nivel en un campo de logs estructurados. Cuando existe, es el nivel de la línea, diga lo
    # que diga el mensaje. Primero la clave JSON entre comillas ("level":"info",
    # "severity":"INFO"), que no se confunde con un "level=..." escrito dentro del mensaje;
    # si no hay, logfmt (level=debug).
    _LEVEL_KEYS = r'(?:level|lvl|severity|log\.level|loglevel)'
    JSON_LEVEL = re.compile(r'"' + _LEVEL_KEYS + r'"\s*:\s*"([a-z]+)"', re.IGNORECASE)
    LOGFMT_LEVEL = re.compile(r'(?<![\w.-])' + _LEVEL_KEYS + r'="?([a-z]+)\b', re.IGNORECASE)
    NOISE_NAMES = frozenset({'info', 'debug', 'trace'})

    @classmethod
    def is_noise_line(cls, line: str) -> bool:
        """True si el nivel de la línea es INFO, DEBUG o TRACE.

        En logs estructurados manda el campo de nivel. En texto plano, el primer nivel que aparece."""
        structured = cls.JSON_LEVEL.search(line) or cls.LOGFMT_LEVEL.search(line)
        if structured:
            return structured.group(1).lower() in cls.NOISE_NAMES
        noise = cls.NOISE_LEVEL.search(line)
        if noise is None:
            return False
        signal = cls.SIGNAL_LEVEL.search(line)
        return signal is None or noise.start() < signal.start()

    @classmethod
    def clean(cls, content: str) -> str:
        """Elimina hashes, UUIDs, direcciones de memoria del contenido."""
        for key, pattern in cls.PATTERNS_TO_STRIP.items():
            content = re.sub(pattern, f'[{key.upper()}]', content, flags=re.IGNORECASE)
        return content

    @classmethod
    def filter_noise(cls, content: str) -> str:
        """Elimina líneas INFO, DEBUG, TRACE y trunca líneas muy largas."""
        lines = content.split('\n')
        filtered = []
        for line in lines:
            # Saltar líneas de ruido (INFO/DEBUG/TRACE)
            if cls.is_noise_line(line):
                continue
            # Truncar líneas muy largas (stack traces verbosos)
            if len(line) > 300:
                filtered.append(line[:300] + '... [truncated]')
                continue
            filtered.append(line)
        return '\n'.join(filtered)

    # Fallos de sistema que cuentan como P0. Cada término va con sus propios límites para que
    # no salte dentro de otra palabra (ROOM, ZOOM, BLOOM contienen OOM; SKILLED contiene KILLED).
    # OOM puede ir pegado a KILL (OOMKilled, oom-killer, OOM_KILLER) y OutOfMemory sin espacios
    # (java.lang.OutOfMemoryError).
    SYSTEM_FAILURE = re.compile(
        r'(?<![A-Z0-9])OUT[ _.-]?OF[ _.-]?MEMORY'
        r'|(?<![A-Z0-9])OOM(?:[ _-]?KILL(?:ED|ER)?)?(?![A-Z0-9])'
        r'|\bKILLED\b|\bSIGKILL\b|\bSEGFAULT\b|\bSIGSEGV\b'
    )

    @classmethod
    def estimate_severity_local(cls, content: str) -> tuple:
        """
        Estima severidad sin LLM.
        Retorna (nivel: str, confidence: float)
        """
        content_upper = content.upper()

        # Contar indicadores de severidad
        fatal_count = len(re.findall(r'\bFATAL\b|\bCRITICAL\b', content_upper))
        error_count = len(re.findall(r'\[ERROR\]|\bERROR\b|\bEXCEPTION\b|\bCRASH\b', content_upper))
        warn_count = len(re.findall(r'\[WARN\]|\bWARNING\b|\bWARN\b', content_upper))

        # Indicadores críticos de sistema
        has_oom = bool(cls.SYSTEM_FAILURE.search(content_upper))
        has_timeout = bool(re.search(r'TIMEOUT|TIMED.OUT|CONNECTION.REFUSED', content_upper))
        has_data_loss = bool(re.search(r'DATA.LOSS|CORRUPTION|ROLLBACK|DEADLOCK', content_upper))

        if fatal_count > 0 or has_oom or has_data_loss:
            return ('P0', 0.9)
        elif error_count > 3 or has_timeout:
            return ('P1', 0.8)
        elif error_count > 0:
            return ('P2', 0.75)
        elif warn_count > 3:
            return ('P2', 0.6)
        elif warn_count > 0:
            return ('P3', 0.65)
        else:
            return ('P3', 0.5)

    # Una línea con uno de estos niveles es señal de incidente aunque sea solo un WARN.
    SIGNAL_WORDS = re.compile(r'\b(?:WARN|WARNING|ERROR|FATAL|CRITICAL|EXCEPTION|CRASH|PANIC)\b', re.IGNORECASE)
    # Sin niveles, el texto es una descripción: se analiza si dice algo más que un saludo o una prueba.
    MIN_DESCRIPTION_WORDS = 5

    @classmethod
    def should_send_to_llm(cls, cleaned_content: str, severity: str) -> bool:
        """
        Decide si el contenido (ya sin líneas INFO/DEBUG/TRACE) merece análisis del modelo.

        Solo se queda en local lo que no tiene señal: vacío, ruido puro (todo era INFO/DEBUG/TRACE)
        o un texto de menos de MIN_DESCRIPTION_WORDS palabras. Un solo WARN o ERROR, una
        severidad local P0-P2 o una descripción en texto libre van al modelo (issue #44).
        """
        stripped = cleaned_content.strip()
        if not stripped:
            return False
        if severity in ('P0', 'P1', 'P2') or cls.SIGNAL_WORDS.search(stripped):
            return True
        return len(re.findall(r'\w+', stripped)) >= cls.MIN_DESCRIPTION_WORDS

    @classmethod
    def create_default_postmortem(cls, content: str, severity: str, reason: str, language: str = "es") -> dict:
        """Crea un postmortem básico sin LLM para eventos rutinarios detectados localmente."""
        text = _DEFAULT_TEXT.get(language, _DEFAULT_TEXT["es"])
        return {
            'title': text['title'].format(severity=severity),
            'severity': severity,
            'summary': text['summary'].format(reason=text['reason']),
            'timeline': [],
            'root_cause': text['root_cause'],
            'impact': {
                'users_affected': '0',
                'duration': '< 1 min',
                'services_affected': [],
                'revenue_impact': '$0'
            },
            'actions_taken': [text['action']],
            'action_items': [
                {
                    'description': text['item'],
                    'owner': text['owner'],
                    'priority': 'LOW'
                }
            ],
            'lessons_learned': [text['lesson']],
            'monitoring_recommendations': [],
            'language': language if language in _DEFAULT_TEXT else 'es',
            '_meta': {
                'generated_locally': True,
                'filtered_out': True,
                'filter_reason': reason
            }
        }


_DEFAULT_TEXT = {
    'es': {
        'title': 'Evento Rutinario - Severidad {severity}',
        'reason': 'Contenido insuficiente o ruido operacional detectado localmente',
        'summary': '{reason}. Evento menor que no requiere análisis detallado de postmortem.',
        'root_cause': 'Evento esperado / Ruido operacional detectado localmente.',
        'action': 'Evento registrado automáticamente',
        'item': 'Evaluar si este tipo de eventos requiere alertas adicionales',
        'owner': 'Equipo de SRE',
        'lesson': 'Considerar ajustar umbrales de alertas para reducir ruido operacional',
    },
    'en': {
        'title': 'Routine Event - Severity {severity}',
        'reason': 'Not enough content, or operational noise detected locally',
        'summary': '{reason}. Minor event that does not need a detailed postmortem.',
        'root_cause': 'Expected event / operational noise detected locally.',
        'action': 'Event recorded automatically',
        'item': 'Assess whether this kind of event needs additional alerts',
        'owner': 'SRE team',
        'lesson': 'Consider tuning alert thresholds to reduce operational noise',
    },
}


def process_with_local_filter(content: str, language: str = "es") -> tuple:
    """
    Procesa el contenido con el filtro local.

    Retorna:
        (postmortem_or_none, should_call_llm, severity, cleaned_content)
        - Si should_call_llm=False → usar postmortem_or_none directamente
        - Si should_call_llm=True  → enviar cleaned_content al LLM
    """
    # 1. Limpiar hashes y datos irrelevantes
    cleaned = LocalFilter.clean(content)

    # 2. Filtrar líneas de ruido (INFO/DEBUG)
    filtered = LocalFilter.filter_noise(cleaned)

    # 3. Estimar severidad localmente
    severity, _ = LocalFilter.estimate_severity_local(filtered)

    # 4. Decidir si mandar al LLM
    if not LocalFilter.should_send_to_llm(filtered, severity):
        postmortem = LocalFilter.create_default_postmortem(
            filtered, severity,
            reason='Contenido insuficiente o ruido operacional detectado localmente',
            language=language,
        )
        return (postmortem, False, severity, filtered)

    return (None, True, severity, filtered)
