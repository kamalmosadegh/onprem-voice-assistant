"""Tests del panel M5 (español) + privacidad §8.

Cubren: interfaz offline en español, salud, /api/ask con citas o estado
explícito sin fuente, latencias numéricas, TTS 503/audio, autenticación
demo con RBAC por rol, métricas, historial con búsqueda/filtros/CSV,
tickets, citas (con conflicto), KB (subir/aprobar/activar/desactivar/
reindexar y su efecto real en /api/ask), departamentos, informes,
ajustes, usuarios y auditoría.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voice_assistant.dashboard.app import create_app  # noqa: E402
from voice_assistant.dashboard.store import DataStore  # noqa: E402

CREDENTIALS = {
    "super_admin": ("superadmin@demo.local", "demo-superadmin"),
    "admin": ("admin@demo.local", "demo-admin"),
    "dept_manager": ("responsable@demo.local", "demo-responsable"),
    "operator": ("operador@demo.local", "demo-operador"),
    "read_only": ("lectura@demo.local", "demo-lectura"),
}


@pytest.fixture(scope="module")
def client() -> TestClient:
    # Ollama a un puerto cerrado: respuesta rápida y determinista en tests.
    return TestClient(create_app(demo_accounts=True,
                                 ollama_url="http://127.0.0.1:9/v1"),
                      base_url="http://127.0.0.1")


@pytest.fixture(scope="module")
def tokens(client: TestClient) -> dict[str, str]:
    result = {}
    for role, (email, password) in CREDENTIALS.items():
        response = client.post("/api/auth/login",
                               json={"email": email, "password": password})
        assert response.status_code == 200, response.text
        result[role] = response.json()["token"]
    return result


def auth(tokens: dict[str, str], role: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens[role]}"}


# ---------------------------------------------------------------- interfaz
def test_root_is_spanish_offline_ui(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    html = response.text
    assert 'lang="es"' in html
    for label in ("Resumen", "Llamadas", "Tickets", "Citas",
                  "Base de conocimiento", "Departamentos", "Informes",
                  "Probar asistente", "Ajustes", "Usuarios y roles",
                  "Auditoría", "datos de demostración"):
        assert label.lower() in html.lower(), label
    assert 'id="lang-en"' in html  # conmutador a inglés
    # Sin recursos externos: funciona sin internet.
    assert 'src="http' not in html and "src='http" not in html
    assert 'href="http' not in html and "@import" not in html
    assert "fonts.g" not in html and "cdn" not in html.lower()


def test_health_reports_components_and_privacy_defaults(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    components = body["components"]
    assert components["ollama"]["reachable"] is False  # puerto cerrado en tests
    for name in ("rag", "stt", "tts"):
        assert "available" in components[name]
        assert "detail" in components[name]
    # §8: por defecto ni grabaciones ni transcripciones completas.
    assert body["privacy"]["recordings_enabled"] is False
    assert body["privacy"]["full_transcripts_enabled"] is False
    assert body["demo_data"] is True


# ---------------------------------------------------------------- asistente
def test_ask_returns_citations_and_numeric_latency(client: TestClient) -> None:
    response = client.post(
        "/api/ask", json={"text": "¿Cuál es el horario de atención al público?"})
    assert response.status_code == 200
    body = response.json()
    assert body["has_source"] is True
    assert body["citations"], "debe citar el documento de horarios"
    assert "horario" in body["answer"].lower()
    latency = body["latency"]
    for field in ("retrieval_ms", "llm_ms", "total_ms"):
        assert isinstance(latency[field], (int, float)), field
        assert latency[field] >= 0
    assert latency["total_ms"] >= latency["retrieval_ms"]


def test_ask_explicit_no_source_state(client: TestClient) -> None:
    body = client.post(
        "/api/ask", json={"text": "¿Cuál es la capital de Francia?"}).json()
    assert body["no_source"] is True
    assert body["has_source"] is False
    assert body["citations"] == []
    assert "ninguna fuente" in body["answer"]


def test_ask_rejects_empty_question(client: TestClient) -> None:
    assert client.post("/api/ask", json={"text": ""}).status_code == 422


def test_demo_mode_is_labelled() -> None:
    demo_client = TestClient(create_app(demo=True, rag=None, tts=None,
                                        ollama_url="http://127.0.0.1:9/v1"),
                             base_url="http://127.0.0.1")
    body = demo_client.post(
        "/api/ask", json={"text": "¿Cuál es el horario de atención?"}).json()
    assert body["mode"] == "demo"
    assert body["citations"] or body["no_source"] is True
    assert demo_client.get("/api/health").json()["mode"] == "demo"


def test_tts_unavailable_is_clear_503() -> None:
    no_tts = TestClient(create_app(tts=None, ollama_url="http://127.0.0.1:9/v1"),
                        base_url="http://127.0.0.1")
    response = no_tts.post("/api/tts", json={"text": "Hola, buenos días."})
    assert response.status_code == 503
    assert "TTS" in response.json()["detail"]


def test_injected_rag_and_tts_are_used() -> None:
    class FakeRag:
        def answer(self, question: str) -> dict:
            return {"answer": "Respuesta de prueba.", "mode": "real",
                    "citations": [{"source": "doc.md", "excerpt": "Fragmento.",
                                   "score": 0.9}]}

    class FakeTts:
        def synthesize(self, text: str) -> bytes:
            return b"RIFF" + b"\x00" * 40  # cabecera WAV mínima

    fake_client = TestClient(create_app(
        rag=FakeRag(), tts=FakeTts(), ollama_url="http://127.0.0.1:9/v1"),
        base_url="http://127.0.0.1")
    body = fake_client.post("/api/ask", json={"text": "¿Pregunta?"}).json()
    assert body["mode"] == "real" and body["citations"][0]["source"] == "doc.md"
    audio = fake_client.post("/api/tts", json={"text": "Hola."})
    assert audio.status_code == 200
    assert audio.headers["content-type"].startswith("audio/wav")
    assert float(audio.headers["x-tts-ms"]) >= 0


# ---------------------------------------------------------------- auth/RBAC
def test_login_rejects_wrong_password(client: TestClient) -> None:
    response = client.post("/api/auth/login", json={
        "email": "admin@demo.local", "password": "incorrecta"})
    assert response.status_code == 401


def test_management_api_requires_login(client: TestClient) -> None:
    assert client.get("/api/metrics").status_code == 401
    assert client.get("/api/calls").status_code == 401


def test_me_returns_role(client: TestClient, tokens: dict) -> None:
    body = client.get("/api/auth/me", headers=auth(tokens, "operator")).json()
    assert body["user"]["role"] == "operator"
    assert "password" not in str(body).lower()


# ---------------------------------------------------------------- métricas
def test_metrics_overview(client: TestClient, tokens: dict) -> None:
    body = client.get("/api/metrics?days=14",
                      headers=auth(tokens, "read_only")).json()
    for field in ("total_calls", "answered", "resolved", "transferred",
                  "missed", "pending", "appointments", "avg_duration_s",
                  "resolution_rate", "by_department", "by_day",
                  "peak_hours", "system_status"):
        assert field in body, field
    assert body["total_calls"] > 0
    assert body["answered"] == body["total_calls"] - body["missed"]
    assert 0 <= body["resolution_rate"] <= 1
    assert body["by_day"] and body["by_department"]
    assert len(body["peak_hours"]) == 24
    assert body["demo_data"] is True


# ---------------------------------------------------------------- llamadas
def test_call_history_search_filters_and_spanish_summaries(
        client: TestClient, tokens: dict) -> None:
    headers = auth(tokens, "admin")
    all_calls = client.get("/api/calls", headers=headers).json()
    assert all_calls["count"] > 10
    call = all_calls["calls"][0]
    for field in ("id", "started_at", "duration_s", "caller_number",
                  "language", "reason", "summary_es", "department",
                  "category", "priority", "outcome", "status"):
        assert field in call, field
    assert call["summary_es"]  # resumen siempre en español

    found = client.get("/api/calls", params={"q": "factura"},
                       headers=headers).json()
    assert 0 < found["count"] < all_calls["count"]

    missed = client.get("/api/calls", params={"outcome": "missed"},
                        headers=headers).json()
    assert missed["count"] > 0
    assert all(c["outcome"] == "missed" for c in missed["calls"])

    dept = client.get("/api/calls", params={"department": "Citas"},
                      headers=headers).json()
    assert all(c["department"] == "Citas" for c in dept["calls"])


def test_caller_number_masked_for_low_roles(client: TestClient, tokens: dict) -> None:
    admin_calls = client.get("/api/calls", headers=auth(tokens, "admin")).json()
    readonly_calls = client.get(
        "/api/calls", headers=auth(tokens, "read_only")).json()
    assert "***" not in admin_calls["calls"][0]["caller_number"]
    assert "***" in readonly_calls["calls"][0]["caller_number"]


def test_calls_csv_export_and_rbac(client: TestClient, tokens: dict) -> None:
    response = client.get("/api/calls/export.csv",
                          headers=auth(tokens, "operator"))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    text = response.content.decode("utf-8-sig")
    assert "Resumen (ES)" in text and ";" in text.splitlines()[0]
    forbidden = client.get("/api/calls/export.csv",
                           headers=auth(tokens, "read_only"))
    assert forbidden.status_code == 403


# ---------------------------------------------------------------- tickets
def test_tickets_lifecycle_and_statuses(client: TestClient, tokens: dict) -> None:
    headers = auth(tokens, "operator")
    listing = client.get("/api/tickets", headers=headers).json()
    assert listing["count"] > 0
    assert {t["status"] for t in listing["tickets"]} <= {
        "Pending", "In progress", "Resolved", "Closed"}

    created = client.post("/api/tickets", headers=headers, json={
        "title": "Ticket de prueba", "department": "Citas",
        "priority": "high"})
    assert created.status_code == 201
    ticket_id = created.json()["id"]
    assert created.json()["status"] == "Pending"

    patched = client.patch(f"/api/tickets/{ticket_id}", headers=headers,
                           json={"status": "In progress",
                                 "note": "Revisando con el cliente."})
    assert patched.status_code == 200
    assert patched.json()["status"] == "In progress"
    assert patched.json()["notes"][-1]["text"] == "Revisando con el cliente."
    assert len(patched.json()["history"]) >= 2

    invalid = client.patch(f"/api/tickets/{ticket_id}", headers=headers,
                           json={"status": "Inventado"})
    assert invalid.status_code == 422
    forbidden = client.post("/api/tickets", headers=auth(tokens, "read_only"),
                            json={"title": "No debería poder"})
    assert forbidden.status_code == 403


# ---------------------------------------------------------------- citas
def test_appointments_create_conflict_and_confirm(
        client: TestClient, tokens: dict) -> None:
    headers = auth(tokens, "operator")
    listing = client.get("/api/appointments", headers=headers).json()
    assert listing["count"] > 0
    first = listing["appointments"][0]
    for field in ("client_name", "service", "department", "starts_at",
                  "status", "confirmation_status", "reminder_status"):
        assert field in first, field

    payload = {"client_name": "Cliente Prueba", "service": "Consulta",
               "department": "Recepción", "starts_at": "2030-01-07T10:00:00Z",
               "duration_min": 30}
    created = client.post("/api/appointments", headers=headers, json=payload)
    assert created.status_code == 201
    duplicate = client.post("/api/appointments", headers=headers, json=payload)
    assert duplicate.status_code == 409  # sin duplicados/solapamientos

    confirmed = client.patch(
        f"/api/appointments/{created.json()['id']}", headers=headers,
        json={"status": "confirmed"})
    assert confirmed.json()["confirmation_status"] == "sent"
    assert confirmed.json()["reminder_status"] == "scheduled"


# ---------------------------------------------------------------- KB
def test_kb_admin_affects_answers(client: TestClient, tokens: dict) -> None:
    headers = auth(tokens, "dept_manager")
    listing = client.get("/api/kb", headers=headers).json()
    statuses = {d["status"] for d in listing["documents"]}
    assert {"active", "inactive", "pending"} <= statuses

    created = client.post("/api/kb", headers=headers, json={
        "title": "Procedimiento zorblax", "category": "Soporte",
        "department": "Soporte técnico",
        "content": "El procedimiento zorblax consiste en reiniciar el "
                   "equipo y comprobar el indicador luminoso verde.",
        "status": "pending"})
    assert created.status_code == 201
    doc_id = created.json()["id"]

    # Pendiente de aprobación: aún no responde.
    before = client.post("/api/ask",
                         json={"text": "¿Qué es el procedimiento zorblax?"}).json()
    assert before["no_source"] is True

    approved = client.patch(f"/api/kb/{doc_id}",
                            headers=auth(tokens, "admin"),
                            json={"status": "active"})
    assert approved.json()["status"] == "active"
    assert approved.json()["version"] >= 2

    after = client.post("/api/ask",
                        json={"text": "¿Qué es el procedimiento zorblax?"}).json()
    assert after["has_source"] is True
    assert any("zorblax" in c["title"].lower() for c in after["citations"])

    reindexed = client.post(f"/api/kb/{doc_id}/reindex", headers=headers)
    assert reindexed.status_code == 200
    assert reindexed.json()["reindexed"] is True

    client.patch(f"/api/kb/{doc_id}", headers=headers,
                 json={"status": "inactive"})
    disabled = client.post(
        "/api/ask", json={"text": "¿Qué es el procedimiento zorblax?"}).json()
    assert disabled["no_source"] is True

    forbidden = client.post("/api/kb", headers=auth(tokens, "operator"),
                            json={"title": "X", "content": "Contenido."})
    assert forbidden.status_code == 403


# ---------------------------------------------------------------- departamentos
def test_departments_crud_and_rbac(client: TestClient, tokens: dict) -> None:
    headers = auth(tokens, "admin")
    created = client.post("/api/departments", headers=headers, json={
        "name": "Logística", "extension": "150",
        "hours": "L–V 08:00–16:00", "routing_rule": "Envíos y recogidas"})
    assert created.status_code == 201
    dept_id = created.json()["id"]

    patched = client.patch(f"/api/departments/{dept_id}", headers=headers,
                           json={"extension": "151"})
    assert patched.json()["extension"] == "151"

    duplicate = client.post("/api/departments", headers=headers,
                            json={"name": "Logística"})
    assert duplicate.status_code == 409

    forbidden = client.post("/api/departments",
                            headers=auth(tokens, "dept_manager"),
                            json={"name": "Otra"})
    assert forbidden.status_code == 403

    assert client.delete(f"/api/departments/{dept_id}",
                         headers=headers).status_code == 200


# ---------------------------------------------------------------- informes/ajustes/usuarios/auditoría
def test_reports_and_export(client: TestClient, tokens: dict) -> None:
    headers = auth(tokens, "admin")
    body = client.get("/api/reports?days=30", headers=headers).json()
    for field in ("by_language", "by_outcome", "tickets_by_status",
                  "by_department", "peak_hours", "resolution_rate"):
        assert field in body, field
    export = client.get("/api/reports/export.csv?days=30", headers=headers)
    assert export.status_code == 200
    assert "Tasa de resolución" in export.content.decode("utf-8-sig")


def test_settings_rbac(client: TestClient, tokens: dict) -> None:
    body = client.get("/api/settings", headers=auth(tokens, "read_only")).json()
    assert body["settings"]["primary_language"] == "es"
    assert body["settings"]["recordings_enabled"] is False

    patched = client.patch("/api/settings", headers=auth(tokens, "admin"),
                           json={"retention_days": 60})
    assert patched.json()["settings"]["retention_days"] == 60
    forbidden = client.patch("/api/settings",
                             headers=auth(tokens, "operator"),
                             json={"retention_days": 30})
    assert forbidden.status_code == 403


def test_users_and_audit(client: TestClient, tokens: dict) -> None:
    body = client.get("/api/users", headers=auth(tokens, "admin")).json()
    roles = {u["role"] for u in body["users"]}
    assert roles == {"super_admin", "admin", "dept_manager",
                     "operator", "read_only"}
    assert client.get("/api/users",
                      headers=auth(tokens, "operator")).status_code == 403

    audit = client.get("/api/audit", headers=auth(tokens, "super_admin")).json()
    actions = {e["action"] for e in audit["entries"]}
    assert "login" in actions
    assert client.get("/api/audit",
                      headers=auth(tokens, "operator")).status_code == 403


def test_store_seeds_every_screen() -> None:
    store = DataStore()
    assert len(store.departments) >= 5
    assert len(store.calls) >= 30
    assert {t["status"] for t in store.tickets} == {
        "Pending", "In progress", "Resolved", "Closed"}
    assert len(store.appointments) >= 10
    assert len(store.kb_documents) >= 6
    assert all(c["demo"] for c in store.calls)
    # Sin transcripciones completas por defecto (§8).
    assert all("transcript" not in c for c in store.calls)
