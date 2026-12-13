# Arquitectura

*([English version](ARCHITECTURE.md))*

Postmortem.ai convierte logs, stacktraces o una descripción libre en un postmortem estructurado. Este documento explica el flujo, qué datos salen del servidor y dónde están los límites de confianza.

## Flujo de un análisis

```
Navegador ──POST /api/analyze──▶ Flask
  (X-Client-Id)                   │
                                  ├─ Fase 1 · Filtro local
                                  │    Aparta INFO/DEBUG/TRACE (también en JSON y logfmt), hashes,
                                  │    UUIDs y direcciones para el triage y la caché (el modelo
                                  │    recibe el texto sin este filtro). Solo responde sin llamar
                                  │    a la IA si no queda señal: vacío, ruido puro o un texto muy
                                  │    corto. Un WARN/ERROR o una descripción libre van al modelo.
                                  │
                                  ├─ Fase 2 · Caché por similitud (aislada por navegador)
                                  │    Hash exacto o similitud Jaccard ≥ 0,70 sobre palabras clave,
                                  │    solo entre los análisis previos del mismo X-Client-Id.
                                  │
                                  └─ Fase 3 · Modelo de lenguaje
                                       Si el log no cabe en el límite del proveedor, se reduce:
                                       se agrupan las líneas repetidas y se conservan primero
                                       las de WARN/ERROR y los cambios (deploy, config…).
                                       Groq (GPT-OSS 120B), GPT-OSS 20B si el primero está
                                       limitado, y Anthropic Claude como respaldo. Un modelo
                                       propio compatible con OpenAI configurado es el único
                                       proveedor de la cadena (ver el README).
                                  │
                                  ▼
                       Postmortem JSON ─▶ forma normalizada ─▶ comprobación contra el log
                                       ─▶ base de datos ─▶ { id, postmortem }
```

Con `DEMO_MODE=true` no se ejecuta ninguna fase: solo se aceptan los incidentes de ejemplo y se devuelve su postmortem guardado en `backend/demo/`.

El resultado tiene un esquema fijo: título, severidad (P0–P4), resumen, timeline tipado, causa raíz, impacto, acciones tomadas, tareas de seguimiento, lecciones y recomendaciones de monitoreo. La interfaz y los exportadores (PDF y Markdown) consumen ese mismo JSON.

### Después de la respuesta del modelo

- **Forma** (`backend/services/postmortem_shape.py`). Si el modelo devuelve una entrada del timeline o una tarea como texto, incluso con un objeto JSON dentro del texto, se convierte en objeto. Lo mismo se aplica al leer del historial o de la caché y al exportar, para los registros guardados antes de esta corrección.
- **Comprobación contra el log** (`backend/services/verification.py`). Se hace contra el log completo enmascarado, no solo contra la parte que vio el modelo. Las líneas de evidencia, las citas de la causa raíz, las horas del timeline y las versiones u horas de las acciones tomadas tienen que aparecer en el log; si no, se quitan y quedan anotadas en `_verification` para que la interfaz las muestre. Las versiones, horas y cifras de impacto que no se pueden quitar sin reescribir el texto solo se señalan.
- **Reducción del log** (`backend/services/log_reduction.py`). Si hubo que reducirlo, el resultado lleva `_input_reduction` y la interfaz avisa de que el modelo no vio el log entero.

Estos avisos solo aparecen en la interfaz; el PDF y el Markdown no los incluyen.

## Componentes

| Capa | Dónde | Responsabilidad |
|------|-------|-----------------|
| Interfaz | `frontend/` (React 18, Vite, Tailwind, i18next) | Entrada de logs, resultado, historial, dashboard. Español e inglés. |
| API | `backend/app.py`, `backend/routes/` | Análisis, historial, exportación, estadísticas. Límite de peticiones por IP. |
| Pipeline | `backend/services/` | Filtro local, caché, reducción de logs largos, proveedores LLM, comprobación contra el log, generación de PDF y Markdown. |
| Persistencia | `backend/models/postmortem.py` | PostgreSQL en producción, SQLite en local. Migraciones aditivas al arrancar. |

## Propiedad anónima y privacidad

No hay cuentas de usuario. Cada navegador genera un identificador aleatorio (`crypto.randomUUID`), lo guarda en `localStorage` y lo envía en la cabecera `X-Client-Id` (`frontend/src/services/api.js`).

El servidor nunca guarda ese identificador: guarda su SHA-256 en la columna `owner_hash` (`backend/services/owner.py`). Con él:

- `GET /api/postmortems` devuelve solo los postmortems de ese navegador. Sin identificador, la lista está vacía.
- `DELETE /api/postmortems/:id` solo borra si el postmortem pertenece a ese navegador; en otro caso responde 404.
- La caché de la fase 2 solo reutiliza resultados del mismo navegador. Una persona nunca recibe un postmortem generado a partir de los logs de otra.
- `GET /api/postmortems/:id` sigue funcionando para cualquiera que tenga el enlace. Los IDs son UUID v4 y la respuesta no incluye `owner_hash`.

Los postmortems creados antes de esta versión no tienen propietario: siguen accesibles por enlace, pero no aparecen en ningún historial ni se pueden borrar desde la interfaz.

Esto no es autenticación. Quien copie el `localStorage` de un navegador obtiene su historial. Es el equilibrio elegido para una herramienta sin registro.

## Datos que salen del servidor

- Antes de la fase 1, `backend/services/redaction.py` sustituye los secretos habituales por `[REDACTED]`. Es de mejor esfuerzo y no cubre datos personales.
- El contenido enmascarado (reducido si no cabe en el límite del proveedor, sin el filtro de ruido de la fase 1) se envía a Groq o a Anthropic para generar el postmortem, salvo que configures un modelo propio compatible con OpenAI (`OPENAI_COMPATIBLE_BASE_URL` + `OPENAI_COMPATIBLE_MODEL`): entonces ese endpoint es el único proveedor, los respaldos externos quedan desactivados y el texto va solo allí. Ninguno de los dos proveedores externos usa los datos de su API para entrenar por defecto, pero el texto sí sale de nuestra infraestructura. Por eso la interfaz pide quitar contraseñas y tokens antes de pegar.
- La base de datos guarda el postmortem generado y, en la caché, hasta 2.000 caracteres del contenido normalizado (sin timestamps, IPs, UUIDs ni números largos).

## Límites de confianza

| Entrada | Tratamiento |
|---------|-------------|
| Texto pegado por la persona | Se trata como datos. Se enmascaran los secretos habituales antes de llegar al modelo y nunca se ejecuta. |
| Respuesta del modelo | Se parsea como JSON y se normaliza su forma. Si no es JSON válido, el análisis falla con un error en lugar de mostrar contenido inventado. Después se compara con el log y se quita lo que no aparece en él. |
| `X-Client-Id` | Se valida con `^[A-Za-z0-9-]{16,128}$`. Un valor inválido se trata como anónimo. |
| Navegador | CSP estricta (`script-src 'self'`, `font-src 'self'`), `X-Frame-Options: DENY`, sin cookies. Las fuentes se sirven desde el propio dominio. |

## Verificación

- `cd frontend && npm run check` ejecuta ESLint y el build de producción.
- `cd backend && python -m pytest tests` prueba, entre otras cosas, el aislamiento entre navegadores, el borrado, el enlace compartido, la migración de bases existentes, el filtro local, la reducción de logs largos, la comprobación contra el log y las exportaciones.
- GitHub Actions (`.github/workflows/ci.yml`) ejecuta ambos en cada push y pull request.
