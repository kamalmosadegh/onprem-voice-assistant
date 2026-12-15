# Panel de administración (M5) + privacidad (§8)

Interfaz principal en **español** (pliego §M5) con conmutador a inglés.
Una sola página HTML/CSS/JS en línea: sin CDN, sin fuentes ni imágenes
externas, funciona sin internet en la red local.

## Ejecutar

```bash
cd ~/workspace/voice-assistant
.venv/bin/python -m voice_assistant.dashboard
# Panel en http://127.0.0.1:8000   (VA_HOST / VA_PORT para cambiar)
```

Equivalente: `.venv/bin/uvicorn voice_assistant.dashboard.app:app --host 127.0.0.1 --port 8000`

Cuentas demo (autenticación local de demostración, contraseñas con hash
PBKDF2; se muestran también en la pantalla de acceso):

| Correo | Contraseña | Rol |
|---|---|---|
| superadmin@demo.local | demo-superadmin | Superadministrador |
| admin@demo.local | demo-admin | Administrador |
| responsable@demo.local | demo-responsable | Responsable de departamento |
| operador@demo.local | demo-operador | Operador |
| lectura@demo.local | demo-lectura | Solo lectura |

## Qué incluye (§11.1–11.9)

- **Resumen**: totales/contestadas/resueltas/transferidas/perdidas/
  pendientes, citas, duración media, tasa de resolución, por departamento,
  por día, horas punta, estado del sistema; filtros de periodo/departamento.
- **Llamadas**: historial con resumen siempre en español, búsqueda y filtros
  (departamento, resultado, idioma, fechas), export CSV (BOM + `;`, Excel ES).
  El número se enmascara para operador/solo lectura (§8).
- **Tickets**: estados `Pending / In progress / Resolved / Closed`,
  asignación, notas e historial.
- **Citas**: lista con confirmación/recordatorio, crear/confirmar/cancelar,
  rechazo de solapamientos en el mismo departamento (409).
- **Base de conocimiento**: subir (texto o .txt/.md/.csv leído en el
  navegador), aprobar, activar/desactivar, reindexar, eliminar, versiones.
  Solo los documentos **activos** responden en `/api/ask`: el índice RAG real
  (TF-IDF de `voice_assistant.rag`) se reconstruye al cambiar la KB.
- **Departamentos**: CRUD con extensión, horario, enrutamiento y duración
  de cita.
- **Informes**: volumen/departamento/categoría/idioma/resultado/tickets/
  horas punta + export CSV.
- **Probar asistente**: conversación con citas por respuesta, estado
  explícito «sin fuente», latencia por etapa (STT/recuperación/LLM/TTS)
  medida en el servidor y botón Escuchar (`/api/tts`, cabecera `X-TTS-Ms`).
- **Ajustes**: horario, zona horaria, idioma, voz, saludo, escalado,
  retención, grabaciones/transcripciones (desactivadas por defecto),
  notificaciones, integraciones.
- **Usuarios y roles / Auditoría**: RBAC aplicado en el servidor
  (super_admin > admin > dept_manager > operator > read_only) y registro
  de auditoría de accesos, exportaciones y cambios, sin contenido sensible.

## Demo vs real

- **Datos sembrados: sintéticos** (nombres, teléfonos +34 6XX, llamadas,
  tickets, citas, documentos), etiquetados como demo en la interfaz y con
  `demo_data: true` en la API. Almacén en memoria: se resiembra al
  reiniciar. Punto de integración en producción: PostgreSQL local.
- **Real**: recuperación RAG sobre los documentos activos de la KB con
  citas; respuesta del LLM local si Ollama responde (`VA_LLM_BASE_URL`,
  def. `http://127.0.0.1:11434/v1`), si no, extractiva etiquetada
  `rag-extractive`. Sin fuente relevante: estado explícito, nunca inventa.
  TTS/STT se detectan vía `create_tts()`/`create_stt()` del equipo; si no
  hay motor, `/api/tts` devuelve 503 con el motivo.
- **Demo forzado**: `VA_DASHBOARD_DEMO=1` usa respuestas extractivas
  etiquetadas `mode: "demo"` sin el motor RAG.
- **Autenticación**: stub local demo. En producción: proveedor de identidad
  de la empresa, TLS y acceso solo por VPN (§8); cambiar/eliminar las
  cuentas demo.

## Privacidad (§8)

Por defecto no se guardan grabaciones ni transcripciones completas: solo
resumen en español y datos estructurados. Retención configurable, números
enmascarados por rol, exportación restringida por rol y auditada, todo el
procesamiento local y sin llamadas salientes salvo el LLM local.

## API

`GET /` · `GET /api/health` · `POST /api/ask` · `POST /api/tts` ·
`POST /api/auth/login|logout` · `GET /api/auth/me` · `GET /api/metrics` ·
`GET /api/calls` (+`/export.csv`, `/{id}`) · `/api/tickets` ·
`/api/appointments` · `/api/kb` (+`/{id}/reindex`) · `/api/departments` ·
`GET /api/reports` (+`/export.csv`) · `/api/settings` · `/api/users` ·
`GET /api/audit`. Salvo health/ask/tts, todo exige `Authorization: Bearer`.

## Tests

```bash
.venv/bin/python -m pytest tests/test_dashboard.py -q
```
