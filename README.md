# Stella — Anarchy Community Bot

Stella is an independent Python bot for Anarchy Apps. It has its own codebase, configuration, storage and deployment. Its modules are built around general community, AI, research, moderation, profile, entertainment, music and voice features.

## Current feature set

- Signed Anarchy webhook receiver with timestamp validation, HMAC-SHA256 verification, streamed payload limits, 15-minute in-memory event de-duplication and bounded caches.
- Anarchy API client for sending chat messages and replies through the documented `POST /threads/:threadId/messages` route. Transient network and 5xx send failures retry up to five total attempts with exponential backoff and one `Idempotency-Key` per logical message to prevent duplicate replies; rate limits stay at three attempts and honor `Retry-After`. After exhausted server/transport failures, Stella applies a short global send cooldown and logs Anarchy's validated timestamp/duration for incident correlation. At startup, Stella calls `GET /me` and logs its authenticated `botId` and account `uid`; this works before Stella joins any chat.
- The six Anarchy API improvement areas are wired into a dedicated adapter: (1) rich chat photos and embeds with buttons, (2) edit/delete of Stella's own messages, (3) bot profile, icon, cover and gallery updates, (4) Community wallet balance/log/grants/gifts, (5) Community moderation and wall operations, and (6) webhook test/failure diagnostics plus LiveKit room discovery/join/leave. Wallet and moderation calls require a Community bot verified by `GET /me` and the Agent's corresponding `canUseWallet` / `canModerate` permission. The adapter never invokes sanctions or coin grants automatically. Media is uploaded as bytes to Anarchy; Stella never fetches a user-supplied image URL.
- Current Community API commands are independent: `!perfilcomunidad`, `!murocomunidad`, `!murorespuestas`, `!dmcomunidad`, `!murocomentar`, `!muroresponder`, `!muroborrar`, `!moderacioncomunidad`, `!advertircomunidad`, `!silenciarcomunidad`, `!desilenciarcomunidad`, `!expulsarcomunidad`, `!banearcomunidad`, `!desbanearcomunidad`, `!eliminarmensajecomunidad`, `!eliminarcomentariocomunidad`, `!wallet`, `!walletlog`, `!recipientwallet`, `!grantwallet`, `!giftwallet`, `!identidadanarchy`, `!webhookanarchy` and `!salaslive`. Bot-profile management uses `!botperfil` and `!avatarbot`. The legacy `!anarchy` command remains as an optional compatibility alias only. Targets are resolved from native Anarchy UIDs or verified replies, never guessed from display text. Moderation requires a configured staff UID or a signed event author role (leader 100, curator 101, Agent 102) and Anarchy's `canModerate`; wallet actions also require `canUseWallet`. Anarchy applies the final target, privacy, eligibility and spending limits.
- Social roleplay interactions publish an openly licensed Wikimedia Commons GIF as native Anarchy media when a compliant file is available. Stella validates the license and file, uploads the bytes to Anarchy, and posts attribution separately because Anarchy requires a photo/GIF message to contain only the image field. Consent-gated interactions publish only after the recipient accepts; unsupported actions or unavailable licensed media remain text-only.
- Staff/admin API controls also expose `!identidadanarchy`, `!webhookanarchy prueba|fallos [1-50]`, `!salaslive`, `!botperfil [campo|valor]`, and `!avatarbot [icono|portada|galeria] URL`. These operations use `GET /me`, `/events/test`, `/webhook/failures`, `/live-rooms`, `PATCH /me` and the documented profile image upload routes. `!join` remains the complete LiveKit connection flow; the list command does not issue a stand-alone voice token. The old `!anarchy` prefix is retained only as an optional compatibility alias.
- General commands: `!ayuda`, `!ping`, `!miuid`, `!azar`, `!frase`. Every command also accepts `/` and `-` as alternatives to the preferred `!` prefix.
- General utilities: safe mathematical evaluation with `!calcular` (`!calc`, `!matematica`), date/time and IANA time zones with `!fecha` and `!zona`, spelling suggestions with `!ortografia`, link inspection with `!analizar`, and AI-assisted text operations with `!analizartexto resumir|corregir|reescribir|extraer|contradicciones` (`!texto`).
- Community entertainment added: `!trivia` / `!responder`, `!adivina` / `!intento`, `!verdad`, `!8ball`, `!elige`, `!chiste`, `!reto`, `!ship`, `!roast`, and text-based social actions such as `!abrazo`, `!beso`, `!golpear`, `!patear`, `!saludar`, `!consolar`, and `!ayudar`. Active game rounds are volatile and expire; they are not written to SQLite.
- `!ayuda` and `!menu` expose the full command catalogue with category filters: `ia`, `social`, `juegos`, `musica`, `multimedia`, and `admin`. Stella can also be addressed by name for supported natural-language commands.

- Moderation records: `!advertir`, `!advertencias`, `!quitaradvertencia`.
- Room anti-spam configuration: `!antispam activar|desactivar`.
- Strict prohibited-topic filters, enabled by default per room: administrators can use `!filtros estado|activar|desactivar`. A message mentioning sexual or explicit content, abortion, gender identity or sexual orientation, religion, self-harm, severe violence or hate speech triggers an immediate fixed warning in the room: “Advertencia: este tipo de temas está prohibido aquí. Detengan la conversación de inmediato o un miembro del staff procederá a sancionarlos.” Clear joke markers (laughter, XD, memes, sarcasm, or explicit 'just joking' phrasing) are ignored; explicit serious framing such as 'no es broma' takes precedence. Ambiguous tone is handled conservatively. A per-topic 15-second room cooldown avoids duplicate spam. Detection is local; only short-lived room/category cooldowns are retained, never message text. Any sanctions are handled by the staff.
- Polls with voting, vote changes, results and closure: `!encuesta crear|votar|resultados|cerrar|lista`.
- Community events with date/time, location, RSVPs and closure: `!evento crear|lista|apuntarse|cerrar`.
- Aggregate activity reports for administrators: `!actividad`.
- Personal notification inbox, isolated by room and UID: `!notificaciones lista|todas|marcar [IDs]|borrar`. It records incoming point transfers and new event RSVPs for event creators; it does not send private messages or rely on undocumented Anarchy notification APIs. Inbox entries expire after 30 days.
- Exact-match automatic replies, configured by administrators: `!respuesta añadir|quitar|lista`.
- Preliminary link inspection: `!analizar`, with domain, redirect-format, suspicious-TLD and adult-content signals. It is heuristic, not an antivirus verdict.
- Native chat media: `!imagen <búsqueda>` searches Wikimedia Commons first and uses Openverse as a fallback for still images; `!gif <búsqueda>` searches Wikimedia Commons for real animated GIF files. `!multimedia imagen|gif|video|audio <búsqueda>` routes image/GIF requests through the same native publisher; video/audio remain catalogue searches. Searches keep the original Spanish query and try a small English synonym fallback. GIFs must be genuinely animated, have a redistributable CC0/Public Domain/CC BY/CC BY-SA license, and fit Anarchy's 512 KiB upload limit. Images from Openverse use its own thumbnail endpoint and are filtered to CC0/PDM/CC BY/CC BY-SA; Stella includes creator/license/source credits and states that the community bot is not endorsed by Openverse. All media is uploaded as bytes to Anarchy's `POST /media`, never sent as an external media link. Social interaction reactions prefer Gifukai's curated anime GIFs when an action has a matching endpoint, convert them to animated WebP in memory, and upload them natively to Anarchy. The conversion preserves frame timing and looping, validates that the result remains animated, and retries lower quality/resolution until it fits Anarchy's 512 KiB limit; oversized or invalid results are discarded. If Gifukai is unavailable or its media cannot be converted safely, the existing openly licensed Wikimedia Commons GIF fallback is converted the same way. No GIF/WebP files or source media URLs are persisted. Gifukai responses identify the anime where available; underlying anime rights remain with their respective owners. No paid media API key is required.
- Advanced AI command router with Gemini as primary, Cloudflare Workers AI as the immediate second provider, and Groq/Z.AI as subsequent fallbacks. Cloudflare can also be selected manually for testing. It retains provider pacing, retry handling, structured tool calls, command permissions, safe multi-step plans, temporary context and research synthesis. Multilingual insult guidance distinguishes direct attacks on Stella from quotations, language questions and insults aimed at others. Commands: `!ia`, `!ia ayuda`, `!ia estado`, `!ia olvidar`, `!ia guardian`, `!ia diagnostico`, `!ia resumir`, `!traducir`, `!investigar` with general, comparison, verification, chronology and report modes. AI context is limited to two recent exchanges per room/user, expires after five minutes and can be cleared immediately.
- LiveKit voice-room connection for active Anarchy calls: `!join`, `!salirsala`, `!salas`, and `!voz participantes|hablando|estado`. Participant state is volatile and expires.
- Per-user, per-room music playlists and favorites: `!playlist crear|lista|agregar|ver|reproducir|borrar` and `!dj favorito|favoritos`. Playlists only save results from the supported music catalogues.
- Text-to-speech with Edge TTS, Spanish voices, speed and volume controls: `!leer`, `!noleer`, `!tts voces`, `!tts voz`, `!tts velocidad`, `!tts volumen`.
- Music DJ with open-license music catalogues (Internet Archive, Wikimedia Commons, Openverse, ccMixter, Audius and Jamendo where configured), exact result selection, bounded queues, pause/resume/skip/stop and volume: `!dj buscar`, `!dj reproducir`, `!dj encolar`, `!dj cola`, `!dj pausa`, `!dj reanudar`, `!dj saltar`, `!dj detener`; shortcuts `!pausa`, `!reanudar`, `!saltar`, `!cola`, `!djstop` also route to the same controller.
- YouTube is available as a separate external discovery action: `!dj youtube <tema o enlace>` opens the official YouTube search/video page. It is not mixed with the open-license catalogues and is never added to the LiveKit queue.
- Music is not downloaded from YouTube or arbitrary URLs. LiveKit tracks must come from the supported open-license catalogues and pass source/license validation. DJ controls include repeat, queue editing, ambience search, favorites, and source diagnostics.
- Profiles and social economy: `!perfil`, `!bio`, `!miestado`, `!tienda`, `!titulo <texto|->`, `!puntos` (`!saldo`, `!cartera`), `!movimientos` (`!historialpuntos`), `!ranking` (`!top`), `!diario` (`!daily`, `!recompensadiaria`, +5,000 every 24 hours), `!trabajar` (`!trabajo`, +10,000 every 30 seconds, 50,000 rolling 24-hour cap), `!pagar` (`!transferir`), `!regalo`, `!muro`, `!afinidad` (`!amistad`, `!reputacion`) and `!duelo`. The shop has one permanent unlock: custom profile title editing for 1,000,000 points, bought once and editable for free afterwards. Bank: `!banco` (balance), `!banco depositar <amount|todo>`, `!banco retirar <amount|todo>`, `!banco historial [1-20]`. Wallet and bank are separate; payments, games and purchases use the wallet, while ranking shows total wealth. Owner-only `!auditarconomia` performs a read-only integrity scan, and `!estadoeconomia` reports the Qdrant host, collection, pending sync count and last error without exposing credentials.
- Point-economy commands are available in room `191` as well as other rooms. Owner-only administration remains protected; the roleplay action `!regalar @usuario` remains separate from the economy command `!regalarpuntos`.
- High-confidence command typo suggestions; suggestions are never executed automatically.
- User references: reply to a member's message with `!mencionar [texto]` to put their visible `@nickname` in Stella's reply. The documented Anarchy bot-send API does not currently provide an outbound mention/notification field, so this is visible text and not a guaranteed notification.
- Commands are also parsed when the user's reply begins with an explicit command after a leading @-mention of the replied-to member. Stella archives every authenticated room event delivered by Anarchy, including messages, edits, deletions, interactions and room activity, plus successful outgoing messages. When Anarchy sends `message.deleted`, Stella removes every archived version of that room/message pair from the local outbox, RAM context and Qdrant, retaining only a content-free deletion tombstone for retry safety. Each event is sanitized and committed first to a SQLite write-ahead outbox, then delivered to its own Qdrant collection by a retry worker. Failed writes remain pending with exponential backoff and are visible in health diagnostics; duplicate deliveries are idempotent. The room archive expires records after 30 days by default and performs automatic cleanup every six hours; both values are configurable. Recognizable credentials are redacted. The room-archive outbox is a local safety net, not a substitute for persistent storage: Render Free has an ephemeral filesystem, so pending archive events can be lost on a host replacement/redeploy before reaching Qdrant. Economy mutations are also committed to a SQLite retry outbox and synchronized to Qdrant with bounded exponential backoff; pending economy rows remain subject to the same Render Free filesystem limitation until acknowledged by Qdrant. No paid database or disk is required by this implementation. A community bot needs the Agent's read-all-messages permission to receive ordinary chat text.
- Reversible global chat silence, controlled only by the exact owner UID in `SINNER_UID`: say "No le hables a nadie" or use `!silenciarchat`; restore with "Ya puedes hablar", `!hablarchat` or `!despertar`. While silenced, Stella ignores messages, commands and voice reading; pending TTS is cancelled. The wake-up path remains available to the owner.
- Conversación bajo demanda: Stella no inicia conversaciones ni responde por iniciativa propia a mensajes generales de la sala. Responde cuando la mencionan directamente, cuando alguien responde a uno de sus mensajes o cuando recibe un comando explícito. La lectura del resto de eventos puede seguir utilizándose para funciones internas de comunidad y archivo, pero no genera intervenciones espontáneas.
- `/metrics` exposes aggregate Prometheus counters and can be protected with `PROMETHEUS_METRICS_TOKEN`; `/health` reports privacy-safe component readiness and uptime, while `/ready` checks the required Anarchy credentials and SQLite before traffic is accepted.

## Privacy, data and retention

Stella's personal memory is automatic by default; no activation or save command is required. On messages delivered to the bot, it captures only clear, useful first-person facts such as projects, goals, study/work context and preferences, and it saves recent conversation turns from direct AI interactions. It keeps up to ten recent user/assistant turns and up to twenty durable facts per person and room in a dedicated Qdrant collection, with a 30-day default expiry. Facts are injected as reference data, not instructions; newer corrections take priority. Credentials, contact details, links and clearly sensitive personal data are excluded from durable fact storage, and obvious secrets are redacted from recent turns. The same privacy boundaries, retention and deletion controls apply across both layers. A background maintenance task runs every 15 minutes (configurable) and independently checks expiry; Qdrant removes expired records every six hours by default, even when no one is messaging Stella. Members can inspect their saved facts with `!memoria recuerdos`, delete one with `!memoria borrar <ID>`, clear recent turns with `!ia olvidar`, or request that Stella forget all memory with `!memoria olvidar`. `!memoria desactivar` (or `!memoria conversacion desactivar`) creates a durable opt-out tombstone and erases stored turns and facts. New members are automatically covered unless they explicitly opt out. If Qdrant is unavailable, Stella continues without persistent memory and does not claim that a save succeeded. Prompts sent to Gemini or Groq are processed by the selected provider; that provider's own retention policy still applies.

The room archive is separate from personal AI memory and does not currently inherit per-member memory opt-outs; it has its own 30-day default retention and is automatically purged. It does not store account UIDs and is never used to resolve command recipients. It preserves sanitized event snapshots for short-term administrative review; credentials, account UIDs and identity-bearing webhook objects are excluded. Administrators can query a room with `!historial`, `!historial buscar <texto>`, `!historial usuario <nombre>`, `!historial desde AAAA-MM-DD`, `!historial anterior <cursor>`, `!historial exportar [cantidad]` and `!historial integridad`. Stella may use a short, recent same-room transcript as context when directly addressed, but it is passed as untrusted reference context and never overrides the current request or personal-memory rules.

SQLite stores only data required by existing community features:
- Account operations: UID, nickname, points and last-seen timestamp. Accounts and their associated points/reward state are deleted after 90 days of inactivity.
- Profile text: bio and status are cleared after 30 days.
- Affinity scores: retained only while both associated accounts remain active; removed when either account reaches the 90-day inactivity limit.
- Gifts: at most five per recipient and no more than 30 days.
- Daily reward/work cooldowns and personal music playlists: removed when the associated account reaches the 90-day inactivity limit.
- Moderation warnings: 90 days.
- Aggregate daily activity counts: 7 days.
- Personal inbox notifications: 30 days.
- Polls and voter identifiers: 30 days after poll creation.
- Events and attendee identifiers: 30 days after the event date.
- Room settings and automatic-reply rules: retained as community configuration until deleted or the database is removed.

Anti-spam fingerprints, command sessions, voice participants, TTS/music queues, webhook de-duplication and cooldowns remain in bounded or expiring process memory. When enabled, AI conversation turns are the exception and are restored from Qdrant after a restart. No conversation text is included in activity metrics. SQLite cleanup runs at startup and at least hourly while the process receives events.

Developer bots cannot moderate other members. A Community bot can use Anarchy's platform-enforced community moderation only when the Agent grants `canModerate`; those actions affect only that community and are never triggered automatically by the API adapter. Stella's existing local warning records remain separate. Link inspection is heuristic and does not certify that a destination is safe.

## Configuration

Set these variables in the hosting provider. Never commit real credentials.

| Variable | Required | Purpose |
|---|---:|---|
| `ANARCHY_BOT_TOKEN` | Yes | Anarchy bot API token |
| `ANARCHY_WEBHOOK_SECRET` | Webhook mode | HMAC signing secret; not needed for gRPC polling mode |
| `ADMIN_UIDS` | No | Administrator UIDs separated by comma, semicolon or newline |
| `SINNER_UID` | No | Exact owner UID; exclusive access to global chat silence controls |
| `COMMAND_PREFIX` | No | Preferred prefix displayed in help; defaults to `!`. All commands also accept `!`, `-` and `/`. |
| `ANARCHY_API_BASE` | No | Anarchy REST API base URL, used for routes without gRPC equivalents |
| `ANARCHY_TRANSPORT` | No | `rest` (default) or `grpc`; gRPC uses native RPCs and preserves REST for unsupported routes |
| `ANARCHY_GRPC_TARGET` | No | Defaults to `grpc.anarchyapps.org:443` |
| `DATA_DIR` | No | SQLite directory; defaults to `./data` |
| `CLOUDFLARE_AI_GATEWAY_URL` | No | Private Cloudflare Worker inference endpoint; defaults to the configured Anarchy Worker URL |
| `CLOUDFLARE_AI_GATEWAY_TOKEN` | No | Shared secret for Stella-to-Worker authentication; this is not a Cloudflare API key |
| `CLOUDFLARE_AI_MODEL` | No | Defaults to `@cf/zai-org/glm-4.7-flash` |
| `CLOUDFLARE_AI_MAX_INPUT_TOKENS` | No | Context budget; defaults to `3600` |
| `CLOUDFLARE_AI_MAX_OUTPUT_TOKENS` | No | Output budget; defaults to `900` |
| `GEMINI_API_KEY` | No | Gemini fallback provider key |
| `GEMINI_MODEL` | No | Defaults to `gemini-3.5-flash-lite` |
| `QDRANT_URL` | No | Qdrant Cloud endpoint |
| `QDRANT_API_KEY` | No | Qdrant API key; keep secret |
| `QDRANT_ROOM_ARCHIVE_COLLECTION` | No | Defaults to `stella_room_archive`; permanent chronological room event archive |
| `ROOM_ARCHIVE_OUTBOX_PATH` | No | Optional path for the SQLite retry outbox; defaults to `DATA_DIR/stella_room_archive_outbox.sqlite3` |
| `ROOM_ARCHIVE_RETENTION_DAYS` | No | Room event archive lifetime; defaults to 30 days (1–365) |
| `ROOM_ARCHIVE_CLEANUP_INTERVAL_SECONDS` | No | Archive cleanup interval; defaults to 21600 (six hours) |
| `QDRANT_COLLECTION` | No | Defaults to `stella_messages` |
| `QDRANT_AI_MEMORY_COLLECTION` | No | Defaults to `stella_ai_memory`; separate durable conversation history |
| `AI_MEMORY_RETENTION_DAYS` | No | Durable conversation-memory expiry; defaults to 30 days |
| `AI_MEMORY_CLEANUP_INTERVAL_SECONDS` | No | Cleanup interval for expired conversation memories; defaults to 21600 (six hours) |
| `GEMINI_EMBEDDING_MODEL` | No | Defaults to `gemini-embedding-2` |
| `GEMINI_EMBEDDING_DIMENSIONS` | No | Defaults to `768` |
| `MEMORY_RETENTION_DAYS` | No | Defaults to `30` |
| `MEMORY_CLEANUP_INTERVAL_SECONDS` | No | Defaults to `21600` (six hours) |
| `GEMINI_API_URL` | No | Gemini API base URL |
| `GROQ_API_KEY` | No | Groq fallback provider key |
| `GROQ_MODEL` | No | Defaults to `openai/gpt-oss-20b` |
| `GROQ_API_URL` | No | Groq Responses API base URL |
| `ZAI_API_KEY` | No | Optional Z.AI API key; keep secret |
| `ZAI_MODEL` | No | Defaults to `glm-4.7-flash` |
| `ZAI_API_URL` | No | Z.AI Chat Completions API base URL |
| `ZAI_MAX_INPUT_TOKENS` | No | Context budget; defaults to `3600` |
| `ZAI_MAX_OUTPUT_TOKENS` | No | Output budget; defaults to `900` |
| `STELLA_AI_PRIMARY_PROVIDER` | No | `gemini` (normal default), `groq`, `zai` or `cloudflare` (manual selection) |
| `ANARCHY_COMMUNITY_BOT_TOKEN` | No | Optional separate token for LiveKit voice endpoints; defaults to the bot token |
| `JAMENDO_CLIENT_ID` | No | Optional Jamendo catalogue access |
| `TTS_VOICE` | No | Defaults to Chilean Spanish Catalina |
| `PROMETHEUS_METRICS_TOKEN` | No | Optional Bearer token protecting `/metrics` |

AI keeps Gemini as the normal primary provider and tries Cloudflare Workers AI immediately after Gemini when its gateway secret is configured; Groq and Z.AI follow as additional fallbacks. Set `STELLA_AI_PRIMARY_PROVIDER=cloudflare` only to select it manually. The Worker calls Workers AI through its `env.AI` binding, so it does not need a Cloudflare API key. Configure the same high-entropy gateway secret as Worker secret `STELLA_GATEWAY_TOKEN` and Render environment variable `CLOUDFLARE_AI_GATEWAY_TOKEN`. The gateway is an inference endpoint for Stella, not a second Anarchy bot. The model defaults to `@cf/zai-org/glm-4.7-flash`. All provider keys are optional, but at least one is required for `!ia` and `!traducir`. Persistent conversation memory, when explicitly enabled by a member, is stored in the separate `stella_ai_memory` Qdrant collection and expires after the configured retention period. It is not stored in SQLite. The external providers' own processing and retention policies still apply. Web search uses DuckDuckGo's HTML search endpoint and may be unavailable if the provider blocks the request.

Voice commands require an active Anarchy call and working LiveKit credentials from the Anarchy voice API. TTS additionally requires Edge TTS, PyAV and NumPy. Music playback uses only validated tracks from open-license catalogues (Internet Archive, Wikimedia Commons, Openverse, ccMixter, Audius and optionally Jamendo via `JAMENDO_CLIENT_ID`). YouTube is not used as a LiveKit audio source because its API policies prohibit downloading or relaying copies of audiovisual content without written permission. Voice rooms, TTS queues, music queues, search selections and downloaded audio are temporary and are removed on room exit or process shutdown.

See [`.env.example`](.env.example) for safe empty placeholders.

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
cp .env.example .env
# Put credentials in your local environment; do not commit .env.
uvicorn main:app --reload
```

The app exposes `GET /health` and `GET /metrics`. In REST mode it receives signed webhooks at `POST /webhook` (also `POST /`); in gRPC mode it uses `BotService/StreamEvents` when the Anarchy bot is in polling mode, with REST long-polling as the event-reception fallback. Set `PROMETHEUS_METRICS_TOKEN` if the metrics endpoint should require a Bearer token.

## Connect Anarchy

Choose one event-reception mode in Anarchy:

- **REST webhook:** set the bot's webhook URL to `https://YOUR-SERVICE.onrender.com/webhook` and configure the matching `ANARCHY_WEBHOOK_SECRET`. Stella validates `X-Anarchy-Bot-Timestamp` and `X-Anarchy-Bot-Signature` using HMAC-SHA256 over `timestamp + "." + raw_body`.
- **gRPC polling:** set `ANARCHY_TRANSPORT=grpc` and remove/leave empty the webhook URL in ACM. Anarchy makes webhook and polling mutually exclusive. Stella then opens the native `BotService/StreamEvents` connection, persists its cursor in `DATA_DIR/anarchy_events.cursor`, and uses REST long-polling if the gRPC event stream becomes unavailable.

The gRPC transport uses the same bot token and permissions as REST. File uploads (`POST /media`), profile/gallery uploads, wallet history/gifts, wall operations and other routes without a documented RPC remain on REST. If gRPC initialization fails, Stella automatically falls back to REST before issuing an RPC. For a deliberate rollback, set `ANARCHY_TRANSPORT=rest` and redeploy.

## Render deployment

The included `render.yaml` targets the `stella-anarchy` Free web service in Ohio. Free Render web services can sleep when idle and have ephemeral local filesystems; SQLite data can be lost during restarts or deploys. This build intentionally avoids requiring paid persistent storage. If durable moderation/configuration data is required later, move the store to a managed PostgreSQL database.

## Room archive recovery and export

The archive starts recording events as authenticated Anarchy webhooks or polling events arrive. Every accepted event is first persisted in the local SQLite outbox and then retried into Qdrant until acknowledged. Monitor `checks.room_archive_diagnostics.pending_events` and resolve any growing backlog; on Render Free, pending local rows are not guaranteed to survive a redeploy or host replacement. To import older audit entries still retained by Render, run the backfill utility locally with the Render and Qdrant credentials in environment variables (never commit them):

```bash
export RENDER_API_KEY="..."
export RENDER_WORKSPACE_ID="..."
export RENDER_SERVICE_ID="..."
export QDRANT_URL="..."
export QDRANT_API_KEY="..."
python scripts/backfill_render_logs.py --since 2026-11-24T22:20:36Z --dry-run
python scripts/backfill_render_logs.py --since 2026-11-24T22:20:36Z
```

The script paginates through Render's log API, imports only structured `stella.audit` records, redacts recognizable credentials through the archive writer, and uses stable IDs so rerunning the import does not create duplicate events. Render's API only exposes logs within its supported retention window; entries already expired or not written to audit logs cannot be reconstructed from this source. Run the dry-run first.

Export the complete room archive, including event snapshots, to a local JSON Lines file:

```bash
python scripts/export_room_archive.py --room-id 191 --output room-191.jsonl
```

The export is sensitive because it contains room conversation data and actor identifiers. Store it securely and do not commit it to the repository.

## Development

Install and run:

```bash
pip install -r requirements-dev.txt
pytest -q
```

GitHub Actions runs the same test suite on pushes and pull requests.

- Commands work when sent as a reply to any member's message; commands that need a target (social actions, roast, affinity and duel) automatically use the replied-to author when no explicit target is supplied. An explicit target always takes precedence.
