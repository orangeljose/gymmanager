# Sentry observability — GoatGym (GymManager)

Branch: `feature/sentry-observability` · Delivery: stacked-to-main (2 work units) · Test runner: `backend\venv\Scripts\python.exe -m pytest` (backend), `npm run check-types` + `npm run build` (frontend)
Sentry org: `orangeljp` · Projects: `goatgym-backend` (python-flask), `goatgym-frontend` (javascript-react)

## Specs

- **S1** — Usar Sentry SaaS (sentry.io), no self-hosted: "vamos a lo simple con sentry saas". Un proyecto por plataforma.
- **S2** — Backend Flask captura errores con stack trace y contexto de tenant (`business_id`, `branch_id`, `role`), sin enviar PII de clientes: `user_info=False`, `http_bodies=[]`, cookies y query params en denylist.
- **S3** — La suite de tests nunca envía eventos: sin `SENTRY_DSN`, `init_observability()` es no-op.
- **S4** — Los errores que los handlers atrapan y devuelven como JSON 500 también llegan a Sentry (99 bloques `except Exception` en `backend/routes`).
- **S5** — Frontend React/Vite captura errores de render (ErrorBoundary), de navegación (router tracing) y respuestas 5xx de la API; con `userInfo` deshabilitado.
- **S6** — Source maps en el build de producción para stack traces legibles.
- **S7** — `environment` y `release` configurados en Render y Vercel.
- **S8** — Un error real generado por la app llega a Sentry y se muestra título, mensaje y URL.
- **S9** — Session Replay queda fuera por ahora (decisión del usuario: datos personales en pantalla).

## Tasks

- **T1** — Backend: SDK, init temprano, LoggingIntegration(ERROR), helper `capture_error`, tags de auth, guard de tests. Specs: S2, S3, S4. Inline. Done — `187126c`.
- **T2** — Frontend: `@sentry/react`, instrument.ts, ErrorBoundary, router tracing, captura 5xx en api.ts, setUser. Specs: S5. Inline. Done (build + types verdes).
- **T3** — Source maps: `@sentry/vite-plugin` + token en Vercel. Specs: S6. Inline. Código listo; subida pendiente del `SENTRY_AUTH_TOKEN` (el CLI no puede crear org tokens sin re-autorización interactiva).
- **T4** — Producción: env vars Render/Vercel, release/environment. Specs: S7. Pending.
- **T5** — Verificación end-to-end: error real visible en Sentry. Specs: S8. Pending.

## Log

- **L1** — "quiero que agreguemos sentry, como podriamos hacerlo? dame un paso a paso de que y como podriamos agregarlo"
- **L2** — "vamos a lo simple con sentry saas vamos paso a paso"
- **L3** — Handoff oficial de Sentry completado: CLI autenticado, proyectos `goatgym-backend` y `goatgym-frontend` creados en la org `orangeljp`.
- **Evidencia T1** — `sentry-sdk==3.0.2` instalado en `backend/venv`; `pytest -q` → **601 passed** (598 previos + 3 nuevos). `send_default_pii` e `include_local_variables` no existen en SDK 3.x: la política PII va por `data_collection` + `max_request_body_size="never"`.
- **Verificación backend (S8)** — `/sentry-debug` en la app Flask real (puerto 5001) → issue `GOATGYM-BACKEND-2` con stack trace `RuntimeError: Sentry test error ...` en `https://orangeljp.sentry.io/issues/7885343858/`. Ruta temporal eliminada.
- **Frontend** — `npm run check-types` sin errores; `npm run build` OK (1.44 MB, +~190 KB por el SDK). Verificación de un error real pendiente de abrir la app en el navegador.
- **L4** — `sentry token create` falló: "Not allowed to manage org auth tokens ... Re-authorization needs an interactive terminal". El usuario debe crear el org token (`org:ci`) desde la UI o re-autorizando el CLI en una terminal interactiva.
- **Config source maps** — `vite.config.ts` usa `loadEnv` (sin prefijo VITE_) y `disable: !SENTRY_AUTH_TOKEN`; `build.sourcemap='hidden'` + `filesToDeleteAfterUpload`. Sin token el build sigue funcionando y no sube nada.
- **Fix CORS** — `ef4f5ab`: el tracing del frontend agrega `sentry-trace` y `baggage`; hubo que permitirlos en `allow_headers` de Flask-CORS (junto a `traceparent`/`tracestate`).
- **Túnel** — `tunnel: '/sentry-tunnel'` en `instrument.ts`; `vercel.json` reenvía `/sentry-tunnel` al envelope de Sentry y `vite.config.ts` lo proxya en dev. Evita que los ad-blockers descarten eventos. Requiere reiniciar el dev server para tomar el proxy.
- **Decisión** — `LoggingIntegration(event_level=logging.ERROR)` cubre los errores atrapados sin editar 99 bloques; los handlers críticos podrán sumar `capture_error()` con stack trace real en una tarea posterior.
