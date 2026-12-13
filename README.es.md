# Postmortem.ai

[English](README.md) · **Español**

![Postmortem.ai convierte logs caóticos en un postmortem listo para revisar](./frontend/public/og.png)

[![CI](https://github.com/LMerikov/postmortem-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/LMerikov/postmortem-ai/actions/workflows/ci.yml)

> De logs caóticos a un postmortem listo para revisar.

Postmortem.ai convierte logs, stacktraces o una descripción del incidente en un postmortem estructurado: timeline, causa raíz, impacto, tareas de seguimiento y recomendaciones de monitoreo. El resultado se exporta en PDF o Markdown.

**[Prueba la demo en línea →](https://postmortem-ai-demo.onrender.com)** (modo demo: incidentes de ejemplo, sin registro; la primera visita puede tardar un minuto mientras el servidor gratuito despierta)

Español e inglés · Sin registro · Se ejecuta en local (ver [Inicio rápido](#inicio-rápido))

![Pegar logs, generar, revisar la causa raíz y exportar el PDF (interfaz en inglés)](./docs/screenshots/demo.gif)

## Por qué existe

Después de un incidente, el equipo tiene logs, mensajes de chat y memoria. Escribir el postmortem lleva horas y suele quedarse a medias, justo cuando más importa aprender. Postmortem.ai hace el primer borrador para que el equipo dedique su tiempo a revisarlo y decidir, no a transcribir.

El modelo propone; el equipo valida. El documento separa el disparador inicial de los síntomas que provocó, para que la discusión empiece por la causa y no por el ruido.

## Recorrido

1. Pega logs, arrastra un archivo `.log`, `.txt` o `.json`, o describe lo que pasó.
2. Pulsa **Generar postmortem** o `Ctrl/⌘ + Enter`.
3. El servidor enmascara los secretos habituales, revisa localmente si hay señales de incidente, busca un análisis similar previo de tu navegador y, si no lo hay, consulta al modelo. Después, la respuesta se compara con tu log (ver [Cómo usa la IA](#cómo-usa-la-ia)).
4. Revisa el resultado: la cabecera muestra la severidad y la causa raíz; debajo van resumen, timeline, causa raíz (con la conclusión primero y la evidencia línea a línea), impacto y tareas. Lecciones, monitoreo y acciones tomadas vienen plegadas. En móvil, un selector salta entre secciones.
5. Es un borrador del modelo: verifica cada punto contra los logs, marca las tareas y pulsa **Marcar como revisado**. Esas marcas se guardan solo en tu navegador.
6. Exporta a PDF o Markdown, que muestran cuándo se creó el postmortem en tu zona horaria, o copia el JSON a tu herramienta de tickets.
7. Vuelve a él desde **Historial**, que solo muestra lo que generaste en este navegador e indica cuáles faltan por revisar.

![Página principal](docs/screenshots/homepage.jpg)

![Resultado con índice lateral](docs/screenshots/resultado.jpg)

![Historial privado por navegador](docs/screenshots/historial.jpg)

## Inicio rápido

### Requisitos

- Python 3.11 o posterior y Node.js 20 o posterior.
- Una clave de [Groq](https://console.groq.com) o de [Anthropic](https://console.anthropic.com), o un modelo propio con API compatible con OpenAI (ver [Modelo propio o local](#modelo-propio-o-local-compatible-con-openai)). Con las dos claves, Claude actúa como respaldo de Groq.

### Backend

```bash
cd backend
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env            # Agrega GROQ_API_KEY y/o ANTHROPIC_API_KEY, o un modelo local (ver abajo)
python app.py                   # http://127.0.0.1:5000
```

En macOS el puerto 5000 lo ocupa el Receptor AirPlay. Usa otro puerto en el backend y apunta el frontend a él:

```bash
PORT=5050 python app.py
VITE_API_TARGET=http://127.0.0.1:5050 npm run dev   # en frontend/
```

### Frontend

```bash
cd frontend
npm install
npm run dev                     # http://localhost:5173
```

Usa **Cargar ejemplo** para probar con un incidente de pagos ficticio, o **Abrir archivo** con los de [examples/logs](examples/logs) (cinco incidentes ficticios, de P2 a una caída total P0, con su causa raíz esperada).

### Modo demo (sin clave de API)

Con `DEMO_MODE=true` en `backend/.env` puedes publicar una demo sin clave de API. La página ofrece entonces los incidentes de ejemplo. Al analizar uno se devuelve un postmortem ya generado (en español o en inglés): no se llama a ningún modelo ni se procesan logs de visitantes, y cualquier otro log recibe un aviso que remite a este repositorio. El historial, el dashboard y la exportación a PDF o Markdown funcionan igual.

Los postmortems guardados están en [backend/demo](backend/demo); `scripts/generate_demo.py` los regenera con una clave real.

## Cómo usa la IA

- **Groq con GPT-OSS 120B** (`openai/gpt-oss-120b`) es el proveedor principal: rápido, con JSON fiable y razonamiento en esfuerzo bajo. Se cambia con `GROQ_MODEL`.
- **Plan gratuito de Groq.** El límite es de 8.000 tokens por minuto (`GROQ_TPM_LIMIT`): los logs largos se reducen para caber (ver abajo), el servidor cae a `openai/gpt-oss-20b` (`GROQ_FALLBACK_MODEL`) si el principal se satura y, si aun así hay límite, responde 429 con el tiempo de espera y la interfaz reintenta sola.
- **Anthropic Claude** entra como respaldo si Groq falla o no está configurado.
- **Modelo propio compatible con OpenAI**: si `OPENAI_COMPATIBLE_BASE_URL` y `OPENAI_COMPATIBLE_MODEL` están definidos, ese modelo es el **único** proveedor (ver [abajo](#modelo-propio-o-local-compatible-con-openai)): Groq y Anthropic se omiten aunque tengan clave, para que los logs no salgan de tu red.
- Antes de llamar al modelo, un **filtro local** aparta líneas `INFO`/`DEBUG`, hashes, UUIDs y direcciones de memoria para decidir si hay señales de incidente. Si no las hay, responde sin gastar una llamada. El texto filtrado solo se usa para esa decisión y para la caché: el modelo recibe el log con los secretos enmascarados pero con el ruido incluido, reducido si es demasiado largo (ver abajo).
- Una **caché por similitud** reutiliza un análisis previo cuando los logs son casi iguales, solo dentro del mismo navegador.
- Una **comprobación contra el log** se hace después de la respuesta del modelo. Las líneas de evidencia, las citas de la causa raíz, las horas del timeline y las versiones u horas de las acciones tomadas tienen que aparecer en el log; si no, se quitan y la página indica qué se quitó. Las cifras de impacto que no están en el log se señalan en la página.

La respuesta del modelo debe ser JSON con un esquema fijo. Si no lo es, el análisis falla con un error visible; la interfaz nunca rellena huecos con contenido inventado.

### Logs largos y el plan gratuito de Groq

Con la clave gratuita de Groq, cada análisis solo tiene sitio para **unos 2.700 caracteres de log (entre 20 y 35 líneas de un log típico)**: el resto de los 8.000 tokens por minuto se va en las instrucciones y en la respuesta. Los logs más largos no se cortan a ciegas. Las líneas repetidas se agrupan y primero se conservan las que tienen `WARN`/`ERROR` o cambios (deploy, config, terraform…). En la página del resultado aparece **"El modelo no vio el log entero"**, junto con si llegaron todas las líneas con `WARN`/`ERROR`.

Si sueles pegar logs más largos, usa un proveedor con más límite:

- **Plan de pago de Groq:** pon en `GROQ_TPM_LIMIT` los tokens por minuto de tu plan, o `0` si no tiene límite por minuto.
- **Anthropic Claude:** pon `ANTHROPIC_API_KEY` y deja `GROQ_API_KEY` vacía, para que Claude sea el proveedor principal.
- **Modelo propio:** ver la sección siguiente. Recibe hasta 12.000 caracteres de log, igual que Anthropic.

En estos casos el modelo recibe hasta 12.000 caracteres de log. Los más largos se reducen de la misma forma.

### Modelo propio o local (compatible con OpenAI)

Apunta el backend a cualquier modelo que sirva la API de chat completions de OpenAI, por ejemplo [Ollama](https://ollama.com), llama.cpp, LM Studio o vLLM. En `backend/.env`:

```bash
OPENAI_COMPATIBLE_BASE_URL=http://127.0.0.1:11434/v1   # Ejemplo de Ollama: raíz de la API, sin /chat/completions
OPENAI_COMPATIBLE_MODEL=llama3.1
# OPENAI_COMPATIBLE_API_KEY=            # opcional: la mayoría de los servidores locales no piden clave
# OPENAI_COMPATIBLE_TIMEOUT=120         # opcional: segundos máximos de espera por una respuesta
```

Solo se leen los nombres `OPENAI_COMPATIBLE_*`: los genéricos `OPENAI_BASE_URL`, `OPENAI_MODEL` y `OPENAI_API_KEY` se ignoran a propósito, porque suelen estar definidos para otras herramientas y no deben cambiar el proveedor en silencio. No hace falta ninguna clave de Groq ni de Anthropic.

Con la URL base y el modelo definidos, este proveedor es **exclusivo**: es el único de la cadena, tanto en streaming como sin streaming. Las claves de Groq y Anthropic en el mismo `.env` se ignoran y, si el endpoint local falla o responde con JSON inválido, el análisis termina con un error visible en lugar de enviar los logs a un respaldo externo. Con las dos variables vacías, el comportamiento anterior no cambia.

**Ventana de contexto (Ollama):** el prompt de análisis ocupa unos 4500 tokens, así que la longitud de contexto por defecto de Ollama (4096) lo trunca en silencio y el modelo puede responder con un postmortem vacío. Sube el contexto **en el servidor de Ollama** antes de arrancarlo, por ejemplo `OLLAMA_CONTEXT_LENGTH=16384 ollama serve` (o defínela en el entorno del servicio/contenedor de Ollama; esta variable la lee Ollama, no el backend, y un contexto mayor en un modelo que lo soporte consume más RAM). Como red de seguridad, una respuesta sin un título no vacío o sin timeline ni acciones se rechaza ahora con un error que nombra los campos que faltan, en lugar de guardarse y mostrarse como un análisis correcto (un postmortem solo con timeline o solo con acciones sigue siendo válido).

**Tiempos de espera:** un modelo local puede tardar bastante más de 120 s (un arranque en frío en una GPU M-series superó los 120 s) y el valor por defecto del proveedor es 120 s. Pon por ejemplo `OPENAI_COMPATIBLE_TIMEOUT=300` en `backend/.env`. Con gunicorn en producción basta con eso: `gunicorn.conf.py` deriva el timeout del worker de la misma variable (`max(GUNICORN_TIMEOUT, OPENAI_COMPATIBLE_TIMEOUT + 30)`, valores por defecto 120/120 → 150 s), así que define `GUNICORN_TIMEOUT` solo para subir ese suelo; antes, subir únicamente `OPENAI_COMPATIBLE_TIMEOUT` seguía siendo cortado por el worker a los 120 s. Reinicia el backend tras cambiar cualquiera de los dos. Si hay un proxy inverso delante, sube también su tiempo de lectura (el `deploy/nginx.conf` incluido ya usa 300 s).

El modelo recibe las mismas instrucciones, así que debe saber seguirlas y responder con el JSON del esquema fijo; un modelo pequeño puede dar un borrador más débil o inválido, que la página muestra entonces como error. `/api/health` lo anuncia como proveedor primario `openai-compatible`, sin respaldo.

## Arquitectura

| Capa | Tecnología |
|------|------------|
| Interfaz | React 18, Vite, Tailwind CSS, i18next, Framer Motion |
| API | Flask 3, Gunicorn, Flask-Limiter |
| IA | Groq (GPT-OSS 120B), Anthropic Claude o un modelo propio compatible con OpenAI |
| Datos | PostgreSQL en producción, SQLite en local |
| Exportación | ReportLab (PDF) y Markdown |
| Despliegue | Docker, Nginx y PostgreSQL (ver [Despliegue](#despliegue)) |

Flujo, límites de confianza y decisiones en [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md).

## Privacidad y seguridad

- **Historial privado por navegador.** Cada navegador tiene un identificador anónimo; el servidor guarda solo su hash. Nadie ve ni borra los postmortems de otra persona, y la caché no mezcla resultados entre navegadores.
- **Enlaces compartibles.** Quien tenga el enlace de un postmortem puede abrirlo, como en un documento compartido.
- **La revisión es local.** Las tareas marcadas y el estado "revisado" viven en el `localStorage` de cada navegador (solo identificadores y marcas, nunca el contenido). No se comparten con quien abra el enlace ni aparecen en las exportaciones.
- **El servidor enmascara los secretos habituales** (contraseñas, claves de API, tokens, cabeceras de autorización, cookies, claves privadas y credenciales en URLs) antes de llamar al modelo, de la caché y de la base. Es de mejor esfuerzo y no cubre datos personales.
- **Tus logs salen hacia Groq o Anthropic** para generar el análisis, salvo que configures un [modelo propio](#modelo-propio-o-local-compatible-con-openai), en cuyo caso van solo a ese endpoint. Quita igualmente secretos y datos personales antes de pegar.
- Las claves de API viven solo en `backend/.env`, que Git ignora.
- CSP estricta, sin cookies, límite de peticiones por IP y fuentes servidas desde el propio dominio.

## API

| Método | Ruta | Descripción |
|--------|------|-------------|
| POST | `/api/analyze` | Analiza logs y devuelve `{ id, postmortem }` |
| GET | `/api/postmortems` | Historial del navegador (`X-Client-Id`) |
| GET | `/api/postmortems/:id` | Un postmortem por enlace |
| DELETE | `/api/postmortems/:id` | Borra si pertenece al navegador |
| POST | `/api/export/markdown` | Exporta a Markdown |
| POST | `/api/export/pdf` | Exporta a PDF |
| GET | `/api/dashboard` | Resumen del navegador (`X-Client-Id`): totales, severidades y tipos de error |
| GET | `/api/stats` | Contador global de postmortems generados, sin contenido |
| GET | `/api/health` | Estado del servicio (incluye `demo`) |
| GET | `/api/demo` | Si el modo demo está activo y sus incidentes de ejemplo |

## Verificación

```bash
cd frontend && npm run check          # ESLint + build de producción
cd backend && python -m pytest tests  # Aislamiento entre navegadores y migración
python scripts/e2e.py                 # Punta a punta con un modelo real (ver cabecera del script)
```

GitHub Actions ejecuta los dos primeros en cada push y pull request, con dependencias del backend fijadas por hash (`requirements-dev.lock`).

## Contribuir

Las contribuciones son bienvenidas, en español o en inglés. Empieza por [CONTRIBUTING.md](CONTRIBUTING.md).

## Despliegue

El proyecto se desarrolló para la Hackathon CubePath 2026 de [midudev](https://github.com/midudev) × CubePath y estuvo desplegado en un VPS con Docker, Nginx y PostgreSQL. `deploy/setup.sh` documenta cómo levantarlo en un VPS propio.

**Demo pública en Render (gratis).** [render.yaml](render.yaml) despliega la imagen Docker en [modo demo](#modo-demo-sin-clave-de-api), sin claves de API: en [dashboard.render.com](https://dashboard.render.com) elige **New → Blueprint** y selecciona este repositorio. El plan gratuito se duerme tras 15 minutos sin visitas (la siguiente tarda alrededor de un minuto) y el historial se reinicia en cada despliegue, porque SQLite vive en el disco de la instancia.

Para levantar la misma imagen en local:

```bash
docker build -t postmortem-ai .
docker run -p 8080:5000 -e DEMO_MODE=true postmortem-ai    # http://localhost:8080
```

```
Internet → Nginx (TLS) → Docker
                          ├── Flask + Gunicorn (sirve también el build del frontend)
                          └── PostgreSQL
```

Configura `backend/.env` con tus claves (ver `backend/.env.example`). La tabla de postmortems y la caché se migran solas al arrancar (columna `owner_hash`).

## Diseño y producto

- [PRODUCT.md](PRODUCT.md): para quién es, principios y restricciones.
- [DESIGN.md](DESIGN.md): el sistema visual "Catálogo numerado" (negro mate, bloques de severidad, traza polar calculada con los datos del incidente).
- [docs/UX_AUDIT.md](docs/UX_AUDIT.md): auditoría de usabilidad y su seguimiento.

## Autor

Hecho por **Luis Merino**. Formato inspirado en el [Google SRE Book](https://sre.google/sre-book/postmortem-culture/).

## Licencia

[MIT](LICENSE)
