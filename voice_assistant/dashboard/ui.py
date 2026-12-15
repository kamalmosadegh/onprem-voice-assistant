"""Interfaz del panel: una sola página HTML/CSS/JS en línea.

Sin CDN, sin fuentes externas, sin imágenes externas: funciona sin internet
en la red local (requisito on-premise). Idioma principal: español (pliego
§M5), con conmutador a inglés. Los resúmenes de llamadas se muestran siempre
en español, como exige el pliego (§5).
"""

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Asistente de voz — Panel de administración</title>
<style>
  :root{
    --bg:#f5f3ee; --surface:#ffffff; --surface-2:#efeadf; --ink:#1d2126;
    --muted:#5d6570; --border:#ddd6c7; --accent:#0f6b5c; --accent-soft:#e2efeb;
    --sidebar:#1d2126; --sidebar-ink:#e8e4d8; --sidebar-muted:#9aa3ad;
    --warn-bg:#fdf3e0; --warn-border:#e0bd76; --warn-ink:#7a5410;
    --bad:#b3261e; --ok:#0f6b5c; --radius:12px;
    --mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
    --sans:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);
       font-size:14.5px;line-height:1.5}
  button{font-family:inherit;cursor:pointer}
  input,select,textarea{font:inherit;color:var(--ink);background:var(--surface);
    border:1px solid var(--border);border-radius:8px;padding:8px 10px}
  input:focus,select:focus,textarea:focus{outline:2px solid var(--accent);
    outline-offset:1px;border-color:var(--accent)}
  label{display:block;font-size:12.5px;color:var(--muted);margin-bottom:4px}
  .btn{background:var(--accent);color:#fff;border:0;border-radius:8px;
       padding:9px 16px;font-weight:600;font-size:14px}
  .btn:disabled{opacity:.55;cursor:wait}
  .btn.ghost{background:var(--surface);color:var(--accent);
             border:1px solid var(--border);font-weight:500;padding:7px 12px}
  .btn.ghost:hover{border-color:var(--accent)}
  .btn.danger{color:var(--bad)} .btn.danger:hover{border-color:var(--bad)}
  .btn.small{padding:4px 10px;font-size:12.5px}
  .badge{display:inline-block;font-size:11px;font-weight:600;letter-spacing:.03em;
         border-radius:5px;padding:1px 8px;border:1px solid var(--border);
         background:var(--surface-2);color:var(--muted);white-space:nowrap}
  .badge.ok{background:var(--accent-soft);color:var(--accent);border-color:var(--accent)}
  .badge.warn{background:var(--warn-bg);color:var(--warn-ink);border-color:var(--warn-border)}
  .badge.bad{background:#fbe9e7;color:var(--bad);border-color:var(--bad)}
  /* ---------- acceso ---------- */
  #login{position:fixed;inset:0;background:var(--bg);display:flex;
         align-items:center;justify-content:center;padding:20px;z-index:50}
  #login .box{background:var(--surface);border:1px solid var(--border);
              border-radius:16px;padding:32px;max-width:460px;width:100%}
  #login h1{font-size:20px;margin:0 0 4px}
  #login p{color:var(--muted);margin:0 0 18px;font-size:13.5px}
  #login .field{margin-bottom:14px}
  #login input{width:100%}
  #login .btn{width:100%;padding:12px}
  .demo-accounts{margin-top:20px;border-top:1px solid var(--border);padding-top:14px}
  .demo-accounts h2{font-size:12px;text-transform:uppercase;letter-spacing:.07em;
                    color:var(--muted);margin:0 0 10px}
  .demo-accounts button{display:flex;justify-content:space-between;width:100%;
    background:var(--surface-2);border:1px solid var(--border);border-radius:8px;
    padding:8px 12px;margin-bottom:7px;font-size:13px;text-align:left}
  .demo-accounts button:hover{border-color:var(--accent)}
  .demo-accounts .mono{font-family:var(--mono);font-size:12px;color:var(--muted)}
  .error{color:var(--bad);font-size:13.5px;min-height:20px;margin-top:10px}
  /* ---------- estructura ---------- */
  #app{display:none;min-height:100vh}
  #app.show{display:flex}
  aside{width:232px;flex:none;background:var(--sidebar);color:var(--sidebar-ink);
        display:flex;flex-direction:column;padding:20px 14px;position:sticky;
        top:0;height:100vh}
  .brand{display:flex;gap:11px;align-items:center;padding:2px 8px 18px}
  .brand .mark{width:36px;height:36px;border-radius:9px;background:var(--accent);
               display:flex;align-items:center;justify-content:center;color:#fff;flex:none}
  .brand h1{font-size:15.5px;margin:0;line-height:1.25}
  .brand p{margin:0;font-size:12px;color:var(--sidebar-muted)}
  nav{display:flex;flex-direction:column;gap:2px;flex:1}
  nav button{display:flex;gap:10px;align-items:center;background:none;border:0;
    color:var(--sidebar-ink);text-align:left;padding:9px 11px;border-radius:8px;
    font-size:14px;width:100%}
  nav button svg{flex:none;opacity:.75}
  nav button:hover{background:#2a2f36}
  nav button.active{background:var(--accent);color:#fff}
  .side-foot{border-top:1px solid #333a42;padding-top:14px;font-size:12.5px;
             color:var(--sidebar-muted)}
  .side-foot .who{color:var(--sidebar-ink);font-weight:600;font-size:13.5px}
  .side-foot button{background:none;border:1px solid #454e58;color:var(--sidebar-ink);
    border-radius:7px;padding:5px 11px;margin-top:9px;font-size:12.5px}
  main{flex:1;min-width:0;padding:24px 28px 40px;max-width:1280px;margin:0 auto;width:100%}
  .topbar{display:flex;flex-wrap:wrap;gap:12px;align-items:center;
          justify-content:space-between;margin-bottom:6px}
  .topbar h2{font-size:21px;margin:0}
  .lang{display:flex;gap:6px;align-items:center}
  .lang button{border:1px solid var(--border);background:var(--surface);
    border-radius:7px;padding:5px 12px;font-size:13px;color:var(--muted)}
  .lang button.active{background:var(--accent);color:#fff;border-color:var(--accent)}
  #demo-banner{background:var(--warn-bg);border:1px solid var(--warn-border);
    color:var(--warn-ink);border-radius:10px;padding:9px 14px;font-size:13px;
    margin:12px 0 20px}
  .filters{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-end;margin-bottom:18px}
  .filters .field{min-width:150px}
  .filters .grow{flex:1;min-width:220px}
  .filters input,.filters select{width:100%}
  .kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
        gap:14px;margin-bottom:22px}
  .kpi{background:var(--surface);border:1px solid var(--border);
       border-radius:var(--radius);padding:16px}
  .kpi .value{font-size:27px;font-weight:700;line-height:1.15}
  .kpi .label{color:var(--muted);font-size:12.5px;margin-top:3px}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));
        gap:18px;margin-bottom:18px}
  .card{background:var(--surface);border:1px solid var(--border);
        border-radius:var(--radius);padding:18px;margin-bottom:18px}
  .card h3{font-size:12.5px;text-transform:uppercase;letter-spacing:.07em;
           color:var(--muted);margin:0 0 14px}
  .table-wrap{overflow-x:auto}
  table{width:100%;border-collapse:collapse;font-size:13.5px}
  th{text-align:left;color:var(--muted);font-size:11.5px;text-transform:uppercase;
     letter-spacing:.06em;padding:8px 10px;border-bottom:1px solid var(--border);
     white-space:nowrap}
  td{padding:9px 10px;border-bottom:1px solid var(--border);vertical-align:top}
  tr:last-child td{border-bottom:0}
  .mono{font-family:var(--mono);font-size:12.5px}
  .muted{color:var(--muted)} .small{font-size:12.5px}
  .summary{max-width:420px}
  .row-actions{display:flex;gap:6px;flex-wrap:wrap}
  .form-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));
             gap:14px;margin-bottom:14px}
  .form-grid input,.form-grid select,.form-grid textarea{width:100%}
  .bar-row{display:flex;align-items:center;gap:10px;margin-bottom:8px;font-size:13px}
  .bar-row .name{width:150px;flex:none;color:var(--muted);overflow:hidden;
                 text-overflow:ellipsis;white-space:nowrap}
  .bar-row .track{flex:1;height:9px;background:var(--surface-2);border-radius:99px}
  .bar-row .fill{height:100%;background:var(--accent);border-radius:99px;min-width:2px}
  .bar-row .num{font-family:var(--mono);width:44px;text-align:right}
  .status-row{display:flex;justify-content:space-between;padding:7px 0;
              border-bottom:1px solid var(--border);font-size:13.5px}
  .status-row:last-child{border-bottom:0}
  .dot{display:inline-block;width:8px;height:8px;border-radius:50%;
       background:#b9b2a2;margin-right:8px}
  .dot.on{background:var(--ok)} .dot.off{background:var(--bad)}
  /* ---------- asistente ---------- */
  .chat{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:18px;align-items:start}
  @media (max-width:980px){.chat{grid-template-columns:1fr}aside{display:none}}
  #log{display:flex;flex-direction:column;gap:14px;min-height:240px}
  .msg{max-width:94%}
  .msg.user{align-self:flex-end;background:var(--ink);color:#f5f3ee;
            border-radius:14px 14px 4px 14px;padding:10px 15px}
  .msg.assistant{align-self:flex-start;background:var(--surface-2);
    border:1px solid var(--border);border-radius:14px 14px 14px 4px;
    padding:12px 16px;width:100%}
  .msg .who{font-size:11px;text-transform:uppercase;letter-spacing:.07em;
            color:var(--muted);margin-bottom:4px;display:flex;gap:8px;align-items:center}
  .msg.user .who{color:#b9b2a2}
  .sources{margin-top:11px;border-top:1px solid var(--border);padding-top:9px}
  .sources h4{font-size:11px;text-transform:uppercase;letter-spacing:.07em;
              color:var(--muted);margin:0 0 7px}
  .source{border-left:3px solid var(--accent);padding:1px 0 1px 11px;margin-bottom:8px}
  .source .title{font-weight:600;font-size:13.5px}
  .no-source{margin-top:11px;background:var(--warn-bg);
    border:1px solid var(--warn-border);color:var(--warn-ink);
    border-radius:9px;padding:10px 13px;font-size:13.5px}
  .meta{display:flex;flex-wrap:wrap;gap:7px;align-items:center;margin-top:11px}
  .latency-chip{font-family:var(--mono);font-size:12px;color:var(--muted);
    border:1px solid var(--border);border-radius:6px;padding:2px 8px;background:var(--surface)}
  .composer{display:flex;gap:10px;margin-top:16px;align-items:flex-end}
  .composer .field{flex:1} .composer textarea{width:100%;resize:vertical}
  .stage{margin-bottom:13px}
  .stage .row{display:flex;justify-content:space-between;font-size:13.5px;margin-bottom:5px}
  .stage .name{color:var(--muted)} .stage .ms{font-family:var(--mono);font-size:13px}
  .stage .track{height:7px;background:var(--surface-2);border-radius:99px;overflow:hidden}
  .stage .fill{height:100%;background:var(--accent);border-radius:99px}
  .chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
  .chip{border:1px solid var(--border);background:var(--surface-2);border-radius:999px;
        padding:6px 13px;font-size:13px}
  .chip:hover{border-color:var(--accent);color:var(--accent)}
  .notice{font-size:13px;color:var(--warn-ink);margin-top:8px}
</style>
</head>
<body>

<div id="login">
  <div class="box">
    <h1 data-i18n="login_title">Asistente de voz — Panel</h1>
    <p data-i18n="login_sub">Acceso local. Autenticación de demostración: en producción se usaría el proveedor de identidad de la empresa.</p>
    <form id="login-form">
      <div class="field"><label for="login-email" data-i18n="email">Correo electrónico</label>
        <input id="login-email" type="email" autocomplete="username" required></div>
      <div class="field"><label for="login-password" data-i18n="password">Contraseña</label>
        <input id="login-password" type="password" autocomplete="current-password" required></div>
      <button class="btn" type="submit" data-i18n="sign_in">Iniciar sesión</button>
      <div class="error" id="login-error" role="alert"></div>
    </form>
    <div class="demo-accounts" id="demo-accounts">
      <h2 data-i18n="demo_accounts">Cuentas de demostración (datos sintéticos)</h2>
      <div id="demo-account-list"></div>
    </div>
  </div>
</div>

<div id="app">
  <aside>
    <div class="brand">
      <div class="mark" aria-hidden="true">
        <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor"
             stroke-width="2" stroke-linecap="round"><path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4"/></svg>
      </div>
      <div><h1 data-i18n="brand">Asistente de voz</h1>
      <p data-i18n="brand_sub">Panel local · sin nube</p></div>
    </div>
    <nav id="nav" aria-label="Panel"></nav>
    <div class="side-foot">
      <div class="who" id="side-user"></div>
      <div id="side-role"></div>
      <button type="button" id="logout" data-i18n="sign_out">Cerrar sesión</button>
    </div>
  </aside>
  <main>
    <div class="topbar">
      <h2 id="view-title"></h2>
      <div class="lang" role="group" aria-label="Idioma / Language">
        <button type="button" id="lang-es" class="active">ES</button>
        <button type="button" id="lang-en">EN</button>
      </div>
    </div>
    <div id="demo-banner" data-i18n="demo_banner">Datos de demostración sintéticos: nombres, teléfonos, llamadas, tickets y citas son inventados. Los resúmenes se muestran siempre en español.</div>
    <div id="view" aria-live="polite"></div>
  </main>
</div>

<script>
"use strict";
/* ================= i18n: español principal, inglés opcional ================= */
var I18N = {
 es:{login_title:"Asistente de voz — Panel",login_sub:"Acceso local. Autenticación de demostración: en producción se usaría el proveedor de identidad de la empresa.",
  email:"Correo electrónico",password:"Contraseña",sign_in:"Iniciar sesión",sign_out:"Cerrar sesión",
  demo_accounts:"Cuentas de demostración (datos sintéticos)",brand:"Asistente de voz",brand_sub:"Panel local · sin nube",
  demo_banner:"Datos de demostración sintéticos: nombres, teléfonos, llamadas, tickets y citas son inventados. Los resúmenes se muestran siempre en español.",
  nav_overview:"Resumen",nav_calls:"Llamadas",nav_tickets:"Tickets",nav_appointments:"Citas",
  nav_kb:"Base de conocimiento",nav_departments:"Departamentos",nav_reports:"Informes",
  nav_assistant:"Probar asistente",nav_settings:"Ajustes",nav_users:"Usuarios y roles",nav_audit:"Auditoría",
  days:"Periodo (días)",department:"Departamento",all:"Todos",all_f:"Todas",apply:"Aplicar",
  total_calls:"Llamadas totales",answered:"Contestadas",resolved:"Resueltas",transferred:"Transferidas",
  missed:"Perdidas",pending:"Pendientes",appointments:"Citas",avg_duration:"Duración media",
  resolution_rate:"Tasa de resolución",calls_by_day:"Llamadas por día",calls_by_dept:"Llamadas por departamento",
  peak_hours:"Horas punta",system_status:"Estado del sistema",by_category:"Por categoría",
  search:"Buscar",outcome:"Resultado",language:"Idioma",from:"Desde",to:"Hasta",export_csv:"Exportar CSV",
  date:"Fecha y hora",duration:"Duración",caller:"Cliente",reason:"Motivo",summary_es:"Resumen (ES)",
  category:"Categoría",priority:"Prioridad",status:"Estado",actions:"Acciones",phone:"Teléfono",
  title:"Título",assignee:"Asignado a",created:"Creado",new_ticket:"Nuevo ticket",create:"Crear",
  service:"Servicio",confirmation:"Confirmación",reminder:"Recordatorio",new_appointment:"Nueva cita",
  confirm:"Confirmar",cancel:"Cancelar",client:"Cliente",starts_at:"Fecha y hora de inicio",
  document:"Documento",version:"Versión",chunks:"Fragmentos",updated:"Actualizado",source:"Origen",
  activate:"Activar",deactivate:"Desactivar",approve:"Aprobar",reindex:"Reindexar",remove:"Eliminar",
  upload_doc:"Subir documento",doc_title:"Título del documento",content:"Contenido (texto)",
  file_hint:"Archivo .txt/.md/.csv (se lee en su navegador; PDF/Word requieren el pipeline de ingesta)",
  name:"Nombre",extension:"Extensión",hours:"Horario",routing:"Regla de enrutamiento",
  new_department:"Nuevo departamento",edit:"Editar",save:"Guardar",active:"Activo",inactive:"Inactivo",
  reports_note:"Volumen, departamentos, resolución, citas y horas punta en el periodo elegido.",
  by_language:"Por idioma",by_outcome:"Por resultado",tickets_by_status:"Tickets por estado",
  ask_title:"Pregunte a la base de conocimiento",ask:"Preguntar",question:"Su pregunta",
  latency:"Latencia por etapa (última respuesta)",sources:"Fuentes",listen:"Escuchar",
  no_source:"Sin fuente encontrada.",no_source_body:"Ningún documento activo coincidía con la pregunta, por lo que el asistente no ha inventado una respuesta.",
  stt:"Voz a texto (STT)",retrieval:"Recuperación (RAG)",llm:"Modelo de lenguaje (LLM)",
  tts:"Texto a voz (TTS)",total:"Total",you:"Usted",assistant:"Asistente",demo:"Demo",
  settings_note:"Horario, enrutamiento, voz, idioma, instrucciones, escalado, retención, notificaciones e integraciones.",
  business_hours:"Horario comercial",timezone:"Zona horaria",primary_language:"Idioma principal",
  voice:"Voz",greeting:"Saludo (ES)",escalation:"Regla de escalado",retention:"Retención (días)",
  recordings:"Guardar grabaciones completas",transcripts:"Guardar transcripciones completas",
  notifications:"Notificaciones",integrations:"Integraciones",privacy_note:"Privacidad por defecto: sin grabaciones ni transcripciones completas; solo resúmenes y datos estructurados.",
  role:"Rol",users_note:"Roles: superadministrador, administrador, responsable de departamento, operador y solo lectura. El servidor aplica los permisos por rol.",
  audit_note:"Quién hizo qué y cuándo (sin contenido sensible).",when:"Cuándo",user:"Usuario",action:"Acción",entity:"Entidad",
  loading:"Cargando…",empty:"Sin resultados.",seconds:"s",minutes:"min",
  ollama:"Ollama (LLM local)",rag:"Recuperación (RAG)",available:"disponible",unavailable:"no disponible",
  kb_note:"Suba, apruebe, active/desactive y reindexe documentos. Solo los documentos activos responden preguntas.",
  dept_note:"Extensiones, enrutamiento, horarios y duración de cita por departamento.",
  appt_note:"Lista de citas con estado de confirmación y recordatorio. Se rechazan solapamientos en el mismo departamento.",
  ticket_note:"Estados: Pendiente / En curso / Resuelto / Cerrado. Cambie el estado en la tabla.",
  calls_note:"Historial con resumen en español. Su rol puede ver el número enmascarado por privacidad."},
 en:{login_title:"Voice Assistant — Dashboard",login_sub:"Local sign-in. Demo authentication: production would use the company identity provider.",
  email:"Email",password:"Password",sign_in:"Sign in",sign_out:"Sign out",
  demo_accounts:"Demo accounts (synthetic data)",brand:"Voice Assistant",brand_sub:"Local dashboard · no cloud",
  demo_banner:"Synthetic demo data: names, phone numbers, calls, tickets and appointments are invented. Summaries are always shown in Spanish.",
  nav_overview:"Overview",nav_calls:"Calls",nav_tickets:"Tickets",nav_appointments:"Appointments",
  nav_kb:"Knowledge base",nav_departments:"Departments",nav_reports:"Reports",
  nav_assistant:"Test assistant",nav_settings:"Settings",nav_users:"Users & roles",nav_audit:"Audit log",
  days:"Period (days)",department:"Department",all:"All",all_f:"All",apply:"Apply",
  total_calls:"Total calls",answered:"Answered",resolved:"Resolved",transferred:"Transferred",
  missed:"Missed",pending:"Pending",appointments:"Appointments",avg_duration:"Avg duration",
  resolution_rate:"Resolution rate",calls_by_day:"Calls by day",calls_by_dept:"Calls by department",
  peak_hours:"Peak hours",system_status:"System status",by_category:"By category",
  search:"Search",outcome:"Outcome",language:"Language",from:"From",to:"To",export_csv:"Export CSV",
  date:"Date & time",duration:"Duration",caller:"Caller",reason:"Reason",summary_es:"Summary (ES)",
  category:"Category",priority:"Priority",status:"Status",actions:"Actions",phone:"Phone",
  title:"Title",assignee:"Assignee",created:"Created",new_ticket:"New ticket",create:"Create",
  service:"Service",confirmation:"Confirmation",reminder:"Reminder",new_appointment:"New appointment",
  confirm:"Confirm",cancel:"Cancel",client:"Client",starts_at:"Start date & time",
  document:"Document",version:"Version",chunks:"Chunks",updated:"Updated",source:"Source",
  activate:"Activate",deactivate:"Deactivate",approve:"Approve",reindex:"Re-index",remove:"Delete",
  upload_doc:"Upload document",doc_title:"Document title",content:"Content (text)",
  file_hint:".txt/.md/.csv file (read in your browser; PDF/Word need the ingestion pipeline)",
  name:"Name",extension:"Extension",hours:"Hours",routing:"Routing rule",
  new_department:"New department",edit:"Edit",save:"Save",active:"Active",inactive:"Inactive",
  reports_note:"Volume, departments, resolution, appointments and peak hours for the chosen period.",
  by_language:"By language",by_outcome:"By outcome",tickets_by_status:"Tickets by status",
  ask_title:"Ask the knowledge base",ask:"Ask",question:"Your question",
  latency:"Stage latency (last answer)",sources:"Sources",listen:"Listen",
  no_source:"No source found.",no_source_body:"No active document matched the question, so the assistant did not invent an answer.",
  stt:"Speech to text (STT)",retrieval:"Retrieval (RAG)",llm:"Language model (LLM)",
  tts:"Text to speech (TTS)",total:"Total",you:"You",assistant:"Assistant",demo:"Demo",
  settings_note:"Hours, routing, voice, language, instructions, escalation, retention, notifications and integrations.",
  business_hours:"Business hours",timezone:"Timezone",primary_language:"Primary language",
  voice:"Voice",greeting:"Greeting (ES)",escalation:"Escalation rule",retention:"Retention (days)",
  recordings:"Store full recordings",transcripts:"Store full transcripts",
  notifications:"Notifications",integrations:"Integrations",privacy_note:"Privacy by default: no full recordings or transcripts; summaries and structured data only.",
  role:"Role",users_note:"Roles: super admin, admin, department manager, operator and read-only. Permissions are enforced server-side.",
  audit_note:"Who did what, and when (no sensitive content).",when:"When",user:"User",action:"Action",entity:"Entity",
  loading:"Loading…",empty:"No results.",seconds:"s",minutes:"min",
  ollama:"Ollama (local LLM)",rag:"Retrieval (RAG)",available:"available",unavailable:"unavailable",
  kb_note:"Upload, approve, activate/deactivate and re-index documents. Only active documents answer questions.",
  dept_note:"Extensions, routing, hours and appointment duration per department.",
  appt_note:"Appointments with confirmation and reminder status. Overlaps in the same department are rejected.",
  ticket_note:"Statuses: Pending / In progress / Resolved / Closed. Change status in the table.",
  calls_note:"History with Spanish summaries. Your role may see masked numbers for privacy."}
};
var lang = "es";
function t(k){ return (I18N[lang] && I18N[lang][k]) || I18N.es[k] || k; }
function applyI18n(){
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-i18n]").forEach(function(el){
    el.textContent = t(el.getAttribute("data-i18n"));
  });
  document.getElementById("lang-es").className = lang === "es" ? "active" : "";
  document.getElementById("lang-en").className = lang === "en" ? "active" : "";
}
function setLang(next){ lang=next; applyI18n();
  if (typeof renderDemoAccounts === "function") renderDemoAccounts();
  if (me) document.getElementById("side-role").textContent =
    label("role", me.role) + (me.department ? " · " + me.department : "");
  renderNav(); show(currentView); }
document.getElementById("lang-es").addEventListener("click", function(){ setLang("es"); });
document.getElementById("lang-en").addEventListener("click", function(){ setLang("en"); });

/* ================= estado y API ================= */
var token = sessionStorage.getItem("va_token") || "";
var me = null;
var departmentsCache = [];
var currentView = "overview";
function esc(s){ return String(s == null ? "" : s)
  .replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;")
  .replace(/"/g,"&quot;").replace(/'/g,"&#39;"); }
function api(path, options){
  options = options || {};
  options.headers = Object.assign({"Content-Type":"application/json"},
    token ? {"Authorization":"Bearer " + token} : {}, options.headers || {});
  return fetch(path, options).then(function(resp){
    if (resp.status === 401 && token){ signOut(); }
    return resp.json().catch(function(){ return {}; }).then(function(body){
      if (!resp.ok) throw new Error(body.detail || ("Error " + resp.status));
      return body;
    });
  });
}
function downloadCsv(path, filename){
  fetch(path, {headers:{"Authorization":"Bearer " + token}}).then(function(resp){
    if (!resp.ok) return resp.json().then(function(b){ throw new Error(b.detail || resp.status); });
    return resp.blob();
  }).then(function(blob){
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = filename; a.click();
    setTimeout(function(){ URL.revokeObjectURL(a.href); }, 2000);
  }).catch(function(err){ alert(err.message); });
}
function fmtDate(iso){
  if (!iso) return "—";
  var d = new Date(iso);
  return d.toLocaleString(lang === "es" ? "es-ES" : "en-GB",
    {day:"2-digit",month:"2-digit",year:"numeric",hour:"2-digit",minute:"2-digit"});
}
function fmtDuration(s){
  if (!s) return "0 " + t("seconds");
  return Math.floor(s/60) + ":" + String(Math.round(s%60)).padStart(2,"0") + " " + t("minutes");
}
function badge(text, kind){ return '<span class="badge ' + (kind||"") + '">' + esc(text) + "</span>"; }
function outcomeBadge(o){
  var kind = o==="resolved" ? "ok" : o==="missed" ? "bad" :
             (o==="pending"||o==="transferred") ? "warn" : "";
  var labels = {resolved:["Resuelta","Resolved"],answered:["Contestada","Answered"],
    transferred:["Transferida","Transferred"],missed:["Perdida","Missed"],pending:["Pendiente","Pending"]};
  var pair = labels[o] || [o,o];
  return badge(lang==="es" ? pair[0] : pair[1], kind);
}
/* Etiquetas visibles: los valores internos (API) no se muestran crudos,
   para que el panel en español no filtre inglés («pending», «high»…). */
var LABELS = {
 ticket:{"Pending":["Pendiente","Pending"],"In progress":["En curso","In progress"],
   "Resolved":["Resuelto","Resolved"],"Closed":["Cerrado","Closed"]},
 appt:{pending:["Pendiente","Pending"],confirmed:["Confirmada","Confirmed"],
   completed:["Completada","Completed"],cancelled:["Cancelada","Cancelled"]},
 confirm:{pending:["Pendiente","Pending"],sent:["Enviada","Sent"],
   confirmed:["Confirmada","Confirmed"],failed:["Fallida","Failed"]},
 reminder:{pending:["Pendiente","Pending"],sent:["Enviado","Sent"],
   scheduled:["Programado","Scheduled"],failed:["Fallido","Failed"],
   not_scheduled:["No programado","Not scheduled"]},
 priority:{low:["Baja","Low"],normal:["Normal","Normal"],high:["Alta","High"],
   urgent:["Urgente","Urgent"]},
 kb:{active:["Activo","Active"],inactive:["Inactivo","Inactive"],
   pending:["Pendiente","Pending"]},
 source:{upload:["Subido","Upload"],website:["Sitio web","Website"],
   manual:["Manual","Manual"]},
 role:{super_admin:["Superadministrador","Super admin"],admin:["Administrador","Admin"],
   dept_manager:["Responsable de departamento","Department manager"],
   operator:["Operador","Operator"],read_only:["Solo lectura","Read-only"]}
};
function label(kind, value){
  var pair = (LABELS[kind] || {})[value];
  return pair ? (lang === "es" ? pair[0] : pair[1]) : value;
}
function outcomeLabel(o){
  var labels = {resolved:["Resuelta","Resolved"],answered:["Contestada","Answered"],
    transferred:["Transferida","Transferred"],missed:["Perdida","Missed"],
    pending:["Pendiente","Pending"]};
  var pair = labels[o] || [o,o];
  return lang === "es" ? pair[0] : pair[1];
}
function deptOptions(selected, includeAll){
  var html = includeAll ? '<option value="">' + t("all") + "</option>" : "";
  departmentsCache.forEach(function(d){
    html += '<option value="' + esc(d.name) + '"' +
      (d.name===selected ? " selected" : "") + ">" + esc(d.name) + "</option>";
  });
  return html;
}
function bars(rows, nameKey, valueKey){
  var max = Math.max.apply(null, rows.map(function(r){ return r[valueKey]; }).concat([1]));
  return rows.map(function(r){
    return '<div class="bar-row"><span class="name" title="' + esc(r[nameKey]) + '">' +
      esc(r[nameKey]) + '</span><span class="track"><span class="fill" style="display:block;width:' +
      Math.max(2, r[valueKey]/max*100) + '%"></span></span><span class="num">' +
      r[valueKey] + "</span></div>";
  }).join("") || '<p class="muted">' + t("empty") + "</p>";
}
function canWrite(kind){
  if (!me) return false;
  var matrix = {
    tickets:["super_admin","admin","dept_manager","operator"],
    appointments:["super_admin","admin","dept_manager","operator"],
    kb:["super_admin","admin","dept_manager"],
    kb_approve:["super_admin","admin"],
    departments:["super_admin","admin"],
    settings:["super_admin","admin"],
    export:["super_admin","admin","dept_manager","operator"]
  };
  return (matrix[kind]||[]).indexOf(me.role) >= 0;
}

/* ================= navegación ================= */
var VIEWS = [
  ["overview","nav_overview","M4 20V10M10 20V4M16 20v-8M22 20H2"],
  ["calls","nav_calls","M5 4h4l2 5-3 2a13 13 0 005 5l2-3 5 2v4a2 2 0 01-2 2A17 17 0 013 6a2 2 0 012-2"],
  ["tickets","nav_tickets","M4 8a2 2 0 012-2h12a2 2 0 012 2v3a3 3 0 000 6v1a2 2 0 01-2 2H6a2 2 0 01-2-2v-1a3 3 0 000-6z"],
  ["appointments","nav_appointments","M5 5h14a1 1 0 011 1v13a1 1 0 01-1 1H5a1 1 0 01-1-1V6a1 1 0 011-1zM4 10h16M8 3v4M16 3v4"],
  ["kb","nav_kb","M5 4h11l3 3v13H5zM16 4v3h3M9 12h6M9 16h6"],
  ["departments","nav_departments","M4 21V6a2 2 0 012-2h8a2 2 0 012 2v15M2 21h20M9 8h2M13 8h2M9 12h2M13 12h2"],
  ["reports","nav_reports","M6 3h9l4 4v14H6zM15 3v4h4M9 17v-4M12 17V9M15 17v-6"],
  ["assistant","nav_assistant","M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4"],
  ["settings","nav_settings","M12 15a3 3 0 100-6 3 3 0 000 6zM19 12a7 7 0 00-.1-1.2l2-1.5-2-3.4-2.3 1a7 7 0 00-2-1.2L14.2 3h-4l-.4 2.7a7 7 0 00-2 1.2l-2.3-1-2 3.4 2 1.5A7 7 0 005 12c0 .4 0 .8.1 1.2l-2 1.5 2 3.4 2.3-1a7 7 0 002 1.2l.4 2.7h4l.4-2.7a7 7 0 002-1.2l2.3 1 2-3.4-2-1.5c.1-.4.1-.8.1-1.2z"],
  ["users","nav_users","M16 19a4 4 0 00-8 0M12 11a3.5 3.5 0 100-7 3.5 3.5 0 000 7zM19 19a4 4 0 00-3-3.9M17.5 4.6a3.5 3.5 0 010 6.8"],
  ["audit","nav_audit","M5 4h14v16H5zM9 9h6M9 13h6M9 17h4"]
];
function renderNav(){
  document.getElementById("nav").innerHTML = VIEWS.map(function(v){
    return '<button type="button" data-view="' + v[0] + '"' +
      (v[0]===currentView ? ' class="active"' : "") + ">" +
      '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="' + v[2] + '"/></svg>' +
      esc(t(v[1])) + "</button>";
  }).join("");
  document.querySelectorAll("#nav button").forEach(function(btn){
    btn.addEventListener("click", function(){ show(btn.getAttribute("data-view")); });
  });
  var current = VIEWS.filter(function(v){ return v[0]===currentView; })[0];
  document.getElementById("view-title").textContent = current ? t(current[1]) : "";
}
function show(view){
  currentView = view;
  renderNav();
  var el = document.getElementById("view");
  el.innerHTML = '<p class="muted">' + t("loading") + "</p>";
  var renderers = {overview:viewOverview, calls:viewCalls, tickets:viewTickets,
    appointments:viewAppointments, kb:viewKb, departments:viewDepartments,
    reports:viewReports, assistant:viewAssistant, settings:viewSettings,
    users:viewUsers, audit:viewAudit};
  (renderers[view] || viewOverview)(el);
}
function fail(el){ return function(err){
  el.innerHTML = '<div class="card"><p class="error">' + esc(err.message) + "</p></div>"; }; }

/* ================= resumen / métricas ================= */
function periodFilters(prefix){
  return '<div class="filters">' +
    '<div class="field"><label>' + t("days") + '</label>' +
    '<select id="' + prefix + '-days">' +
    [7,14,30,90].map(function(d){ return '<option value="' + d + '"' +
      (d===14 ? " selected" : "") + ">" + d + "</option>"; }).join("") +
    "</select></div>" +
    '<div class="field"><label>' + t("department") + '</label>' +
    '<select id="' + prefix + '-dept">' + deptOptions("", true) + "</select></div>" +
    '<button class="btn ghost" id="' + prefix + '-apply">' + t("apply") + "</button></div>";
}
function systemStatusHtml(status){
  function row(name, ok, detail){
    return '<div class="status-row"><span><span class="dot ' + (ok?"on":"off") +
      '"></span>' + esc(name) + '</span><span class="muted small">' +
      (ok ? t("available") : t("unavailable")) +
      (detail ? " · " + esc(detail) : "") + "</span></div>";
  }
  return row(t("ollama"), status.ollama.reachable, status.ollama.url) +
         row(t("rag"), status.rag.available, status.rag.detail) +
         row(t("stt"), status.stt.available, status.stt.detail) +
         row(t("tts"), status.tts.available, status.tts.detail);
}
function viewOverview(el){
  el.innerHTML = periodFilters("ov") + '<div id="ov-body"></div>';
  function load(){
    var days = document.getElementById("ov-days").value;
    var dept = document.getElementById("ov-dept").value;
    api("/api/metrics?days=" + days + (dept ? "&department=" + encodeURIComponent(dept) : ""))
    .then(function(m){
      var kpis = [
        [m.total_calls,t("total_calls")],[m.answered,t("answered")],
        [m.resolved,t("resolved")],[m.transferred,t("transferred")],
        [m.missed,t("missed")],[m.pending,t("pending")],
        [m.appointments,t("appointments")],
        [fmtDuration(m.avg_duration_s),t("avg_duration")],
        [Math.round(m.resolution_rate*100) + " %",t("resolution_rate")]
      ];
      document.getElementById("ov-body").innerHTML =
        '<div class="kpis">' + kpis.map(function(k){
          return '<div class="kpi"><div class="value">' + esc(k[0]) +
            '</div><div class="label">' + esc(k[1]) + "</div></div>"; }).join("") + "</div>" +
        '<div class="grid">' +
          '<section class="card"><h3>' + t("calls_by_day") + "</h3>" +
            bars(m.by_day, "day", "calls") + "</section>" +
          '<section class="card"><h3>' + t("calls_by_dept") + "</h3>" +
            bars(m.by_department, "department", "calls") + "</section>" +
          '<section class="card"><h3>' + t("peak_hours") + "</h3>" +
            bars(m.peak_hours.filter(function(h){ return h.calls>0; })
              .map(function(h){ return {hour:h.hour+":00",calls:h.calls}; }),
              "hour", "calls") + "</section>" +
          '<section class="card"><h3>' + t("system_status") + "</h3>" +
            systemStatusHtml(m.system_status) + "</section>" +
        "</div>";
    }).catch(fail(el));
  }
  document.getElementById("ov-apply").addEventListener("click", load);
  load();
}

/* ================= llamadas ================= */
function viewCalls(el){
  el.innerHTML = '<p class="muted">' + t("calls_note") + "</p>" +
    '<div class="filters">' +
    '<div class="field grow"><label>' + t("search") + '</label>' +
    '<input id="call-q" type="search" placeholder="LL-0001, factura, María…"></div>' +
    '<div class="field"><label>' + t("department") + '</label><select id="call-dept">' +
      deptOptions("", true) + "</select></div>" +
    '<div class="field"><label>' + t("outcome") + '</label><select id="call-outcome">' +
      '<option value="">' + t("all") + "</option>" +
      ["resolved","answered","transferred","missed","pending"].map(function(o){
        return '<option value="' + o + '">' + outcomeLabel(o) + "</option>"; }).join("") +
      "</select></div>" +
    '<div class="field"><label>' + t("language") + '</label><select id="call-lang">' +
      '<option value="">' + t("all_f") + '</option><option value="es">ES</option>' +
      '<option value="en">EN</option><option value="fr">FR</option></select></div>' +
    '<div class="field"><label>' + t("from") + '</label><input id="call-from" type="date"></div>' +
    '<div class="field"><label>' + t("to") + '</label><input id="call-to" type="date"></div>' +
    '<button class="btn ghost" id="call-apply">' + t("apply") + "</button>" +
    (canWrite("export") ? '<button class="btn" id="call-export">' + t("export_csv") + "</button>" : "") +
    '</div><div class="card"><div class="table-wrap" id="call-table"></div></div>';
  function query(){
    var params = new URLSearchParams();
    [["q","call-q"],["department","call-dept"],["outcome","call-outcome"],
     ["language","call-lang"],["date_from","call-from"],["date_to","call-to"]]
    .forEach(function(pair){
      var v = document.getElementById(pair[1]).value.trim();
      if (v) params.set(pair[0], v);
    });
    return params.toString();
  }
  function load(){
    api("/api/calls?" + query()).then(function(data){
      var rows = data.calls.map(function(c){
        return "<tr><td class='mono'>" + esc(c.id) + "<br><span class='muted'>" +
          fmtDate(c.started_at) + "</span></td>" +
          "<td>" + fmtDuration(c.duration_s) + "</td>" +
          "<td>" + esc(c.caller_name) + "<br><span class='mono muted'>" +
          esc(c.caller_number) + "</span></td>" +
          "<td>" + esc(c.language.toUpperCase()) + "</td>" +
          "<td>" + esc(c.reason) + "<br><span class='muted small'>" +
          esc(c.category) + "</span></td>" +
          "<td class='summary'>" + esc(c.summary_es) + "</td>" +
          "<td>" + esc(c.department) + "</td>" +
          "<td>" + esc(label("priority", c.priority)) + "</td>" +
          "<td>" + outcomeBadge(c.outcome) +
          (c.appointment_id ? "<br><span class='mono muted'>" + esc(c.appointment_id) + "</span>" : "") +
          (c.transferred_to ? "<br><span class='muted small'>→ " + esc(c.transferred_to) + "</span>" : "") +
          "</td></tr>";
      }).join("");
      document.getElementById("call-table").innerHTML =
        "<table><thead><tr><th>ID / " + t("date") + "</th><th>" + t("duration") +
        "</th><th>" + t("caller") + "</th><th>" + t("language") + "</th><th>" +
        t("reason") + "</th><th>" + t("summary_es") + "</th><th>" + t("department") +
        "</th><th>" + t("priority") + "</th><th>" + t("outcome") +
        "</th></tr></thead><tbody>" + (rows || "<tr><td colspan='9'>" + t("empty") +
        "</td></tr>") + "</tbody></table>" +
        '<p class="muted small">' + data.count + " · demo</p>";
    }).catch(fail(el));
  }
  document.getElementById("call-apply").addEventListener("click", load);
  document.getElementById("call-q").addEventListener("keydown", function(ev){
    if (ev.key === "Enter") load(); });
  var exportBtn = document.getElementById("call-export");
  if (exportBtn) exportBtn.addEventListener("click", function(){
    downloadCsv("/api/calls/export.csv?" + query(), "historial-llamadas.csv"); });
  load();
}

/* ================= tickets ================= */
var TICKET_STATUSES = ["Pending","In progress","Resolved","Closed"];
function viewTickets(el){
  el.innerHTML = '<p class="muted">' + t("ticket_note") + "</p>" +
    '<div class="filters">' +
    '<div class="field"><label>' + t("status") + '</label><select id="tick-status">' +
      '<option value="">' + t("all") + "</option>" +
      TICKET_STATUSES.map(function(s){ return '<option value="' + s + '">' + label("ticket", s) + "</option>"; }).join("") +
      "</select></div>" +
    '<div class="field"><label>' + t("department") + '</label><select id="tick-dept">' +
      deptOptions("", true) + "</select></div>" +
    '<button class="btn ghost" id="tick-apply">' + t("apply") + "</button></div>" +
    (canWrite("tickets") ?
      '<section class="card"><h3>' + t("new_ticket") + '</h3>' +
      '<form id="ticket-form"><div class="form-grid">' +
      '<div><label>' + t("title") + '</label><input id="nt-title" required></div>' +
      '<div><label>' + t("category") + '</label><input id="nt-category" value="General"></div>' +
      '<div><label>' + t("department") + '</label><select id="nt-dept">' + deptOptions("") + "</select></div>" +
      '<div><label>' + t("priority") + '</label><select id="nt-priority">' +
      ["low","normal","high"].map(function(pr){ return '<option value="' + pr + '"' + (pr==="normal" ? " selected" : "") + ">" + label("priority", pr) + "</option>"; }).join("") + "</select></div>" +
      '<div><label>' + t("assignee") + '</label><input id="nt-assignee" value="' + (lang==="es" ? "Sin asignar" : "Unassigned") + '"></div>' +
      '</div><button class="btn" type="submit">' + t("create") + "</button></form></section>" : "") +
    '<div class="card"><div class="table-wrap" id="ticket-table"></div></div>';
  function load(){
    var params = new URLSearchParams();
    var status = document.getElementById("tick-status").value;
    var dept = document.getElementById("tick-dept").value;
    if (status) params.set("status", status);
    if (dept) params.set("department", dept);
    api("/api/tickets?" + params.toString()).then(function(data){
      var rows = data.tickets.map(function(ticket){
        var statusCell = canWrite("tickets") ?
          '<select data-ticket-status="' + ticket.id + '">' +
          TICKET_STATUSES.map(function(s){
            return '<option value="' + s + '"' + (s===ticket.status ? " selected" : "") + ">" + label("ticket", s) + "</option>";
          }).join("") + "</select>" : badge(label("ticket", ticket.status));
        return "<tr><td class='mono'>" + esc(ticket.id) + "</td><td><strong>" +
          esc(ticket.title) + "</strong><br><span class='muted small'>" +
          esc(ticket.category) + (ticket.call_id ? " · " + esc(ticket.call_id) : "") +
          "</span>" + (ticket.notes.length ?
            "<br><span class='muted small'>" + esc(ticket.notes[ticket.notes.length-1].text) + "</span>" : "") +
          "</td><td>" + esc(ticket.department) + "</td><td>" + esc(label("priority", ticket.priority)) +
          "</td><td>" + esc(ticket.assignee) + "</td><td>" + statusCell +
          "</td><td class='muted small'>" + fmtDate(ticket.created_at) + "</td></tr>";
      }).join("");
      document.getElementById("ticket-table").innerHTML =
        "<table><thead><tr><th>ID</th><th>" + t("title") + "</th><th>" + t("department") +
        "</th><th>" + t("priority") + "</th><th>" + t("assignee") + "</th><th>" +
        t("status") + "</th><th>" + t("created") + "</th></tr></thead><tbody>" +
        (rows || "<tr><td colspan='7'>" + t("empty") + "</td></tr>") + "</tbody></table>";
      document.querySelectorAll("[data-ticket-status]").forEach(function(select){
        select.addEventListener("change", function(){
          api("/api/tickets/" + select.getAttribute("data-ticket-status"), {
            method:"PATCH", body:JSON.stringify({status:select.value})
          }).then(load).catch(function(err){ alert(err.message); load(); });
        });
      });
    }).catch(fail(el));
  }
  document.getElementById("tick-apply").addEventListener("click", load);
  var form = document.getElementById("ticket-form");
  if (form) form.addEventListener("submit", function(ev){
    ev.preventDefault();
    api("/api/tickets", {method:"POST", body:JSON.stringify({
      title:document.getElementById("nt-title").value,
      category:document.getElementById("nt-category").value,
      department:document.getElementById("nt-dept").value,
      priority:document.getElementById("nt-priority").value,
      assignee:document.getElementById("nt-assignee").value
    })}).then(function(){ form.reset(); load(); })
      .catch(function(err){ alert(err.message); });
  });
  load();
}

/* ================= citas ================= */
function viewAppointments(el){
  el.innerHTML = '<p class="muted">' + t("appt_note") + "</p>" +
    '<div class="filters">' +
    '<div class="field"><label>' + t("department") + '</label><select id="appt-dept">' +
      deptOptions("", true) + "</select></div>" +
    '<div class="field"><label>' + t("status") + '</label><select id="appt-status">' +
      '<option value="">' + t("all") + "</option>" +
      ["pending","confirmed","completed","cancelled"].map(function(s){
        return '<option value="' + s + '">' + label("appt", s) + "</option>"; }).join("") + "</select></div>" +
    '<button class="btn ghost" id="appt-apply">' + t("apply") + "</button></div>" +
    (canWrite("appointments") ?
      '<section class="card"><h3>' + t("new_appointment") + '</h3>' +
      '<form id="appt-form"><div class="form-grid">' +
      '<div><label>' + t("client") + '</label><input id="na-client" required></div>' +
      '<div><label>' + t("phone") + '</label><input id="na-phone" placeholder="+34 6XX XXX XXX"></div>' +
      '<div><label>' + t("service") + '</label><input id="na-service" value="Consulta"></div>' +
      '<div><label>' + t("department") + '</label><select id="na-dept">' + deptOptions("Citas") + "</select></div>" +
      '<div><label>' + t("starts_at") + '</label><input id="na-when" type="datetime-local" required></div>' +
      '<div><label>' + t("duration") + ' (min)</label><input id="na-duration" type="number" value="30" min="5" max="480"></div>' +
      '</div><button class="btn" type="submit">' + t("create") + "</button></form></section>" : "") +
    '<div class="card"><h3>' + (lang==="es" ? "Calendario (próximos 7 días)" : "Calendar (next 7 days)") +
    '</h3><div id="appt-calendar" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px"></div></div>' +
    '<div class="card"><div class="table-wrap" id="appt-table"></div></div>';
  function load(){
    var params = new URLSearchParams();
    var dept = document.getElementById("appt-dept").value;
    var status = document.getElementById("appt-status").value;
    if (dept) params.set("department", dept);
    if (status) params.set("status", status);
    api("/api/appointments?" + params.toString()).then(function(data){
      var today = new Date(); today.setHours(0,0,0,0);
      var cal = "";
      for (var i = 0; i < 7; i++){
        var day = new Date(today.getTime() + i*86400000);
        var dayAppts = data.appointments.filter(function(a){
          var d = new Date(a.starts_at);
          return d.getFullYear()===day.getFullYear() && d.getMonth()===day.getMonth() &&
                 d.getDate()===day.getDate() && a.status!=="cancelled"; });
        cal += '<div style="border:1px solid var(--border);border-radius:10px;padding:10px;' +
          (i===0 ? "background:var(--accent-soft)" : "") + '">' +
          '<div class="muted small">' + day.toLocaleDateString(lang==="es"?"es-ES":"en-GB",
            {weekday:"short",day:"2-digit",month:"2-digit"}) + "</div>" +
          (dayAppts.length ? dayAppts.map(function(a){
              return '<div class="small" style="margin-top:6px"><strong>' +
                new Date(a.starts_at).toLocaleTimeString(lang==="es"?"es-ES":"en-GB",
                  {hour:"2-digit",minute:"2-digit"}) + "</strong> " +
                esc(a.client_name) + '<br><span class="muted">' + esc(a.department) +
                "</span></div>"; }).join("")
            : '<div class="muted small" style="margin-top:6px">—</div>') + "</div>";
      }
      document.getElementById("appt-calendar").innerHTML = cal;
      var rows = data.appointments.map(function(a){
        var kind = a.status==="confirmed" ? "ok" : a.status==="cancelled" ? "bad" :
                   a.status==="pending" ? "warn" : "";
        var actions = "";
        if (canWrite("appointments") && a.status !== "cancelled" && a.status !== "completed"){
          actions = '<div class="row-actions">' +
            (a.status !== "confirmed" ?
              '<button class="btn ghost small" data-appt-confirm="' + a.id + '">' + t("confirm") + "</button>" : "") +
            '<button class="btn ghost small danger" data-appt-cancel="' + a.id + '">' + t("cancel") + "</button></div>";
        }
        return "<tr><td class='mono'>" + esc(a.id) + "</td><td>" + fmtDate(a.starts_at) +
          "<br><span class='muted small'>" + a.duration_min + " min</span></td><td>" +
          esc(a.client_name) + "<br><span class='mono muted'>" + esc(a.phone) + "</span></td><td>" +
          esc(a.service) + "</td><td>" + esc(a.department) + "</td><td>" +
          badge(label("appt", a.status), kind) + "</td><td class='small'>" +
          esc(label("confirm", a.confirmation_status)) +
          "</td><td class='small'>" + esc(label("reminder", a.reminder_status)) +
          "</td><td>" + actions + "</td></tr>";
      }).join("");
      document.getElementById("appt-table").innerHTML =
        "<table><thead><tr><th>ID</th><th>" + t("date") + "</th><th>" + t("client") +
        "</th><th>" + t("service") + "</th><th>" + t("department") + "</th><th>" +
        t("status") + "</th><th>" + t("confirmation") + "</th><th>" + t("reminder") +
        "</th><th>" + t("actions") + "</th></tr></thead><tbody>" +
        (rows || "<tr><td colspan='9'>" + t("empty") + "</td></tr>") + "</tbody></table>";
      [["data-appt-confirm","confirmed"],["data-appt-cancel","cancelled"]].forEach(function(pair){
        document.querySelectorAll("[" + pair[0] + "]").forEach(function(btn){
          btn.addEventListener("click", function(){
            api("/api/appointments/" + btn.getAttribute(pair[0]), {
              method:"PATCH", body:JSON.stringify({status:pair[1]})
            }).then(load).catch(function(err){ alert(err.message); });
          });
        });
      });
    }).catch(fail(el));
  }
  document.getElementById("appt-apply").addEventListener("click", load);
  var form = document.getElementById("appt-form");
  if (form) form.addEventListener("submit", function(ev){
    ev.preventDefault();
    api("/api/appointments", {method:"POST", body:JSON.stringify({
      client_name:document.getElementById("na-client").value,
      phone:document.getElementById("na-phone").value,
      service:document.getElementById("na-service").value,
      department:document.getElementById("na-dept").value,
      starts_at:new Date(document.getElementById("na-when").value).toISOString(),
      duration_min:parseInt(document.getElementById("na-duration").value, 10) || 30
    })}).then(function(){ form.reset(); load(); })
      .catch(function(err){ alert(err.message); });
  });
  load();
}

/* ================= base de conocimiento ================= */
function viewKb(el){
  el.innerHTML = '<p class="muted">' + t("kb_note") + "</p>" +
    (canWrite("kb") ?
      '<section class="card"><h3>' + t("upload_doc") + '</h3>' +
      '<form id="kb-form"><div class="form-grid">' +
      '<div><label>' + t("doc_title") + '</label><input id="kb-title" required></div>' +
      '<div><label>' + t("category") + '</label><input id="kb-category" value="General"></div>' +
      '<div><label>' + t("department") + '</label><select id="kb-dept">' + deptOptions("") + "</select></div>" +
      '<div><label>' + t("file_hint") + '</label><input id="kb-file" type="file" accept=".txt,.md,.csv,text/plain"></div>' +
      '</div><label>' + t("content") + '</label>' +
      '<textarea id="kb-content" rows="5" style="width:100%" required></textarea>' +
      '<p class="muted small">' + (lang==="es" ? "Estado inicial: pendiente de aprobación." : "Initial status: pending approval.") + "</p>" +
      '<button class="btn" type="submit">' + t("upload_doc") + "</button></form></section>" : "") +
    '<div class="card"><div class="table-wrap" id="kb-table"></div></div>';
  function load(){
    api("/api/kb").then(function(data){
      var rows = data.documents.map(function(d){
        var kind = d.status==="active" ? "ok" : d.status==="pending" ? "warn" : "bad";
        var actions = "";
        if (canWrite("kb")){
          actions = '<div class="row-actions">' +
            (d.status==="pending" && canWrite("kb_approve") ?
              '<button class="btn ghost small" data-kb-approve="' + d.id + '">' + t("approve") + "</button>" : "") +
            (d.status!=="active" && d.status!=="pending" && canWrite("kb_approve") ?
              '<button class="btn ghost small" data-kb-activate="' + d.id + '">' + t("activate") + "</button>" : "") +
            (d.status==="active" ?
              '<button class="btn ghost small" data-kb-deactivate="' + d.id + '">' + t("deactivate") + "</button>" : "") +
            '<button class="btn ghost small" data-kb-reindex="' + d.id + '">' + t("reindex") + "</button>" +
            '<button class="btn ghost small danger" data-kb-delete="' + d.id + '">' + t("remove") + "</button></div>";
        }
        return "<tr><td class='mono'>" + esc(d.id) + "</td><td><strong>" + esc(d.title) +
          "</strong><br><span class='muted small'>" + esc(d.category) + " · " +
          esc(label("source", d.source_type)) + " · " + esc(d.format) + "</span></td><td>" +
          esc(d.department) + "</td><td>" + badge(label("kb", d.status), kind) + "</td><td>v" +
          d.version + "</td><td>" + d.chunks + "</td><td class='muted small'>" +
          fmtDate(d.updated_at) + "</td><td>" + actions + "</td></tr>";
      }).join("");
      document.getElementById("kb-table").innerHTML =
        "<table><thead><tr><th>ID</th><th>" + t("document") + "</th><th>" + t("department") +
        "</th><th>" + t("status") + "</th><th>" + t("version") + "</th><th>" + t("chunks") +
        "</th><th>" + t("updated") + "</th><th>" + t("actions") +
        "</th></tr></thead><tbody>" + (rows || "<tr><td colspan='8'>" + t("empty") +
        "</td></tr>") + "</tbody></table>";
      function bind(attr, fn){
        document.querySelectorAll("[" + attr + "]").forEach(function(btn){
          btn.addEventListener("click", function(){ fn(btn.getAttribute(attr)); });
        });
      }
      bind("data-kb-approve", function(id){ patchKb(id, {status:"active"}); });
      bind("data-kb-activate", function(id){ patchKb(id, {status:"active"}); });
      bind("data-kb-deactivate", function(id){ patchKb(id, {status:"inactive"}); });
      bind("data-kb-reindex", function(id){
        api("/api/kb/" + id + "/reindex", {method:"POST", body:"{}"})
          .then(function(r){ alert(r.note + " (" + (r.index_chunks ?? "—") + (lang==="es" ? " fragmentos)" : " chunks)")); load(); })
          .catch(function(err){ alert(err.message); });
      });
      bind("data-kb-delete", function(id){
        if (!confirm(t("remove") + " " + id + "?")) return;
        api("/api/kb/" + id, {method:"DELETE"}).then(load)
          .catch(function(err){ alert(err.message); });
      });
      function patchKb(id, body){
        api("/api/kb/" + id, {method:"PATCH", body:JSON.stringify(body)})
          .then(load).catch(function(err){ alert(err.message); });
      }
    }).catch(fail(el));
  }
  var fileInput = document.getElementById("kb-file");
  if (fileInput) fileInput.addEventListener("change", function(){
    var file = fileInput.files[0];
    if (!file) return;
    if (!document.getElementById("kb-title").value)
      document.getElementById("kb-title").value = file.name.replace(/\.[^.]+$/, "");
    file.text().then(function(text){
      document.getElementById("kb-content").value = text; });
  });
  var form = document.getElementById("kb-form");
  if (form) form.addEventListener("submit", function(ev){
    ev.preventDefault();
    api("/api/kb", {method:"POST", body:JSON.stringify({
      title:document.getElementById("kb-title").value,
      category:document.getElementById("kb-category").value,
      department:document.getElementById("kb-dept").value,
      content:document.getElementById("kb-content").value,
      source_type:"upload", status:"pending"
    })}).then(function(){ form.reset(); load(); })
      .catch(function(err){ alert(err.message); });
  });
  load();
}

/* ================= departamentos ================= */
function viewDepartments(el){
  el.innerHTML = '<p class="muted">' + t("dept_note") + "</p>" +
    (canWrite("departments") ?
      '<section class="card"><h3 id="dept-form-title">' + t("new_department") + '</h3>' +
      '<form id="dept-form"><input type="hidden" id="nd-id"><div class="form-grid">' +
      '<div><label>' + t("name") + '</label><input id="nd-name" required></div>' +
      '<div><label>' + t("extension") + '</label><input id="nd-ext"></div>' +
      '<div><label>' + t("hours") + '</label><input id="nd-hours"></div>' +
      '<div><label>' + t("routing") + '</label><input id="nd-routing"></div>' +
      '<div><label>' + t("duration") + (lang==="es" ? " cita (min)" : " appointment (min)") + '</label><input id="nd-duration" type="number" value="30" min="5" max="480"></div>' +
      '</div><button class="btn" type="submit">' + t("save") + "</button></form></section>" : "") +
    '<div class="card"><div class="table-wrap" id="dept-table"></div></div>';
  function load(){
    api("/api/departments").then(function(data){
      departmentsCache = data.departments;
      var rows = data.departments.map(function(d){
        var actions = canWrite("departments") ?
          '<div class="row-actions">' +
          '<button class="btn ghost small" data-dept-edit="' + d.id + '">' + t("edit") + "</button>" +
          '<button class="btn ghost small" data-dept-toggle="' + d.id + '">' +
            (d.active ? t("deactivate") : t("activate")) + "</button>" +
          '<button class="btn ghost small danger" data-dept-delete="' + d.id + '">' + t("remove") + "</button></div>" : "";
        return "<tr><td class='mono'>" + esc(d.id) + "</td><td><strong>" + esc(d.name) +
          "</strong></td><td class='mono'>" + esc(d.extension) + "</td><td>" + esc(d.hours) +
          "</td><td class='summary'>" + esc(d.routing_rule) + "</td><td>" +
          d.appointment_duration_min + " min</td><td>" +
          badge(d.active ? t("active") : t("inactive"), d.active ? "ok" : "bad") +
          "</td><td>" + actions + "</td></tr>";
      }).join("");
      document.getElementById("dept-table").innerHTML =
        "<table><thead><tr><th>ID</th><th>" + t("name") + "</th><th>" + t("extension") +
        "</th><th>" + t("hours") + "</th><th>" + t("routing") + "</th><th>" + t("duration") +
        "</th><th>" + t("status") + "</th><th>" + t("actions") +
        "</th></tr></thead><tbody>" + rows + "</tbody></table>";
      document.querySelectorAll("[data-dept-edit]").forEach(function(btn){
        btn.addEventListener("click", function(){
          var d = departmentsCache.filter(function(x){
            return x.id === btn.getAttribute("data-dept-edit"); })[0];
          if (!d) return;
          document.getElementById("nd-id").value = d.id;
          document.getElementById("nd-name").value = d.name;
          document.getElementById("nd-ext").value = d.extension;
          document.getElementById("nd-hours").value = d.hours;
          document.getElementById("nd-routing").value = d.routing_rule;
          document.getElementById("nd-duration").value = d.appointment_duration_min;
          document.getElementById("dept-form-title").textContent = t("edit") + ": " + d.name;
          window.scrollTo({top:0, behavior:"smooth"});
        });
      });
      document.querySelectorAll("[data-dept-toggle]").forEach(function(btn){
        btn.addEventListener("click", function(){
          var d = departmentsCache.filter(function(x){
            return x.id === btn.getAttribute("data-dept-toggle"); })[0];
          api("/api/departments/" + d.id, {method:"PATCH",
            body:JSON.stringify({active:!d.active})}).then(load)
            .catch(function(err){ alert(err.message); });
        });
      });
      document.querySelectorAll("[data-dept-delete]").forEach(function(btn){
        btn.addEventListener("click", function(){
          if (!confirm(t("remove") + "?")) return;
          api("/api/departments/" + btn.getAttribute("data-dept-delete"),
            {method:"DELETE"}).then(load).catch(function(err){ alert(err.message); });
        });
      });
    }).catch(fail(el));
  }
  var form = document.getElementById("dept-form");
  if (form) form.addEventListener("submit", function(ev){
    ev.preventDefault();
    var id = document.getElementById("nd-id").value;
    var body = {name:document.getElementById("nd-name").value,
      extension:document.getElementById("nd-ext").value,
      hours:document.getElementById("nd-hours").value,
      routing_rule:document.getElementById("nd-routing").value,
      appointment_duration_min:parseInt(document.getElementById("nd-duration").value,10)||30};
    api(id ? "/api/departments/" + id : "/api/departments",
        {method:id ? "PATCH" : "POST", body:JSON.stringify(body)})
      .then(function(){ form.reset(); document.getElementById("nd-id").value=""; load(); })
      .catch(function(err){ alert(err.message); });
  });
  load();
}

/* ================= informes ================= */
function viewReports(el){
  el.innerHTML = '<p class="muted">' + t("reports_note") + "</p>" +
    periodFilters("rep") +
    (canWrite("export") ? '<p><button class="btn" id="rep-export">' + t("export_csv") + "</button></p>" : "") +
    '<div id="rep-body"></div>';
  function params(){
    var days = document.getElementById("rep-days").value;
    var dept = document.getElementById("rep-dept").value;
    return "days=" + days + (dept ? "&department=" + encodeURIComponent(dept) : "");
  }
  function load(){
    api("/api/reports?" + params()).then(function(r){
      document.getElementById("rep-body").innerHTML =
        '<div class="kpis">' +
        [[r.total_calls,t("total_calls")],[r.resolved,t("resolved")],
         [Math.round(r.resolution_rate*100)+" %",t("resolution_rate")],
         [r.appointments,t("appointments")],
         [fmtDuration(r.avg_duration_s),t("avg_duration")]].map(function(k){
          return '<div class="kpi"><div class="value">' + esc(k[0]) +
            '</div><div class="label">' + esc(k[1]) + "</div></div>"; }).join("") + "</div>" +
        '<div class="grid">' +
        '<section class="card"><h3>' + t("calls_by_dept") + "</h3>" + bars(r.by_department,"department","calls") + "</section>" +
        '<section class="card"><h3>' + t("by_category") + "</h3>" + bars(r.by_category,"category","calls") + "</section>" +
        '<section class="card"><h3>' + t("by_language") + "</h3>" + bars(r.by_language,"language","calls") + "</section>" +
        '<section class="card"><h3>' + t("by_outcome") + "</h3>" + bars(r.by_outcome.map(function(x){ return {outcome:outcomeLabel(x.outcome),calls:x.calls}; }),"outcome","calls") + "</section>" +
        '<section class="card"><h3>' + t("tickets_by_status") + "</h3>" + bars(r.tickets_by_status.map(function(x){ return {status:label("ticket",x.status),calls:x.tickets}; }),"status","calls") + "</section>" +
        '<section class="card"><h3>' + t("peak_hours") + "</h3>" +
          bars(r.peak_hours.filter(function(h){return h.calls>0;})
            .map(function(h){return {hour:h.hour+":00",calls:h.calls};}),"hour","calls") + "</section>" +
        "</div>";
    }).catch(fail(el));
  }
  document.getElementById("rep-apply").addEventListener("click", load);
  var exportBtn = document.getElementById("rep-export");
  if (exportBtn) exportBtn.addEventListener("click", function(){
    downloadCsv("/api/reports/export.csv?" + params(), "informe.csv"); });
  load();
}

/* ================= probar asistente ================= */
var lastLatency = {stt_ms:null, retrieval_ms:null, llm_ms:null, tts_ms:null, total_ms:null};
function fmtMs(v){
  if (v === null || v === undefined || isNaN(v)) return "—";
  return (v < 10 ? v.toFixed(1) : Math.round(v)) + " ms";
}
function renderStages(){
  var stages = [["stt_ms",t("stt")],["retrieval_ms",t("retrieval")],
                ["llm_ms",t("llm")],["tts_ms",t("tts")]];
  var max = 0;
  stages.forEach(function(s){ var v = lastLatency[s[0]];
    if (typeof v === "number" && v > max) max = v; });
  var html = stages.map(function(s){
    var v = lastLatency[s[0]];
    var pct = (typeof v === "number" && max > 0) ? Math.max(2, v/max*100) : 0;
    return '<div class="stage"><div class="row"><span class="name">' + esc(s[1]) +
      '</span><span class="ms">' + fmtMs(v) + '</span></div>' +
      '<div class="track"><div class="fill" style="width:' + pct + '%"></div></div></div>';
  }).join("");
  html += '<div class="stage"><div class="row"><span class="name"><strong>' + t("total") +
    '</strong></span><span class="ms">' + fmtMs(lastLatency.total_ms) + "</span></div></div>";
  var el = document.getElementById("stages");
  if (el) el.innerHTML = html;
}
function viewAssistant(el){
  el.innerHTML =
    '<div class="chat"><section class="card"><h3>' + t("ask_title") + "</h3>" +
    '<div id="log"></div>' +
    '<div class="chips">' +
    (lang==="es" ? ["¿Cuál es el horario de atención al público?",
     "¿Cómo puedo cambiar o cancelar una cita?",
     "¿Qué pasa si hay un cargo duplicado en mi factura?",
     "¿Cuál es la capital de Francia?"]
    : ["What are your opening hours?",
     "How can I change or cancel an appointment?",
     "What happens if there is a duplicate charge on my invoice?",
     "What is the capital of France?"]).map(function(q){
       return '<button type="button" class="chip">' + esc(q) + "</button>"; }).join("") +
    "</div>" +
    '<form class="composer" id="ask-form"><div class="field">' +
    '<label for="ask-text">' + t("question") + "</label>" +
    '<textarea id="ask-text" rows="2" maxlength="4000"></textarea></div>' +
    '<button class="btn" type="submit" id="ask-btn">' + t("ask") + "</button></form>" +
    '</section><aside style="width:auto;background:none;color:inherit;padding:0;position:static;height:auto">' +
    '<section class="card"><h3>' + t("latency") + '</h3><div id="stages"></div>' +
    '<p class="muted small">STT/TTS: —</p></section>' +
    '<section class="card"><h3>' + t("system_status") + '</h3><div id="ask-health"></div></section>' +
    "</aside></div>";
  renderStages();
  api("/api/health").then(function(h){
    document.getElementById("ask-health").innerHTML = systemStatusHtml(h.components) +
      '<p class="muted small">' + (lang==="es" ? "Modo: " : "Mode: ") + esc(h.mode) + "</p>";
  }).catch(function(){});
  var log = document.getElementById("log");
  function addUser(text){
    var div = document.createElement("div");
    div.className = "msg user";
    div.innerHTML = '<div class="who">' + t("you") + '</div><div>' + esc(text) + "</div>";
    log.appendChild(div); div.scrollIntoView({behavior:"smooth", block:"end"});
  }
  function addAssistant(data){
    var div = document.createElement("div");
    div.className = "msg assistant";
    var modeBadge = data.mode === "demo" ? badge(t("demo"), "warn") : badge(data.mode, "ok");
    var html = '<div class="who">' + t("assistant") + " " + modeBadge + "</div><div>" +
      esc(data.answer) + "</div>";
    if (data.citations && data.citations.length){
      html += '<div class="sources"><h4>' + t("sources") + "</h4>" +
        data.citations.map(function(c, i){
          return '<div class="source"><div class="title">[' + (i+1) + "] " +
            esc(c.title || c.source) + '</div><div class="muted small">' +
            esc(c.snippet || "") + "</div></div>";
        }).join("") + "</div>";
    } else {
      html += '<div class="no-source"><strong>' + t("no_source") + "</strong> " +
        t("no_source_body") + "</div>";
    }
    var lat = data.latency || {};
    html += '<div class="meta">' +
      '<span class="latency-chip">' + t("retrieval") + " " + fmtMs(lat.retrieval_ms) + "</span>" +
      '<span class="latency-chip">LLM ' + fmtMs(lat.llm_ms) + "</span>" +
      '<span class="latency-chip">' + t("total") + " " + fmtMs(lat.total_ms) + "</span>" +
      '<button type="button" class="btn ghost small" style="margin-left:auto">' +
      t("listen") + "</button></div><div class='notice'></div>";
    div.innerHTML = html;
    log.appendChild(div);
    var btn = div.querySelector("button");
    var note = div.querySelector(".notice");
    btn.addEventListener("click", function(){
      btn.disabled = true;
      fetch("/api/tts", {method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({text:data.answer})}).then(function(resp){
        var ms = resp.headers.get("X-TTS-Ms");
        if (ms !== null){ lastLatency.tts_ms = parseFloat(ms); renderStages(); }
        if (!resp.ok) return resp.json().then(function(b){
          throw new Error(b.detail || resp.status); });
        return resp.blob();
      }).then(function(blob){
        var url = URL.createObjectURL(blob);
        var audio = new Audio(url);
        audio.addEventListener("ended", function(){ URL.revokeObjectURL(url); });
        return audio.play();
      }).catch(function(err){ note.textContent = err.message; })
        .then(function(){ btn.disabled = false; });
    });
    div.scrollIntoView({behavior:"smooth", block:"end"});
  }
  function ask(text){
    addUser(text);
    var btn = document.getElementById("ask-btn");
    btn.disabled = true;
    api("/api/ask", {method:"POST", body:JSON.stringify({text:text})})
    .then(function(data){
      var lat = data.latency || {};
      lastLatency = {stt_ms:lat.stt_ms, retrieval_ms:lat.retrieval_ms,
        llm_ms:lat.llm_ms, tts_ms:null, total_ms:lat.total_ms};
      renderStages();
      addAssistant(data);
    }).catch(function(err){
      addAssistant({answer:err.message, citations:[], mode:"error", latency:{}});
    }).then(function(){ btn.disabled = false; });
  }
  document.getElementById("ask-form").addEventListener("submit", function(ev){
    ev.preventDefault();
    var input = document.getElementById("ask-text");
    var text = input.value.trim();
    if (!text) return;
    input.value = "";
    ask(text);
  });
  el.querySelectorAll(".chip").forEach(function(chip){
    chip.addEventListener("click", function(){ ask(chip.textContent.trim()); });
  });
}

/* ================= ajustes / usuarios / auditoría ================= */
function viewSettings(el){
  api("/api/settings").then(function(data){
    var s = data.settings;
    var ro = canWrite("settings") ? "" : " disabled";
    function field(key, label, value, type){
      return '<div><label>' + label + '</label><input id="set-' + key +
        '" type="' + (type||"text") + '" value="' + esc(value) + '"' + ro + "></div>";
    }
    function check(key, label, value){
      return '<div><label><input id="set-' + key + '" type="checkbox"' +
        (value ? " checked" : "") + ro + "> " + label + "</label></div>";
    }
    el.innerHTML = '<p class="muted">' + t("settings_note") + "</p>" +
      '<section class="card"><form id="settings-form"><div class="form-grid">' +
      field("business_hours", t("business_hours"), s.business_hours) +
      field("timezone", t("timezone"), s.timezone) +
      field("primary_language", t("primary_language"), s.primary_language) +
      field("voice", t("voice"), s.voice) +
      field("greeting_es", t("greeting"), s.greeting_es) +
      field("escalation_rule", t("escalation"), s.escalation_rule) +
      field("retention_days", t("retention"), s.retention_days, "number") +
      field("integrations", t("integrations"), s.integrations) +
      check("recordings_enabled", t("recordings"), s.recordings_enabled) +
      check("full_transcripts_enabled", t("transcripts"), s.full_transcripts_enabled) +
      check("notifications_enabled", t("notifications"), s.notifications_enabled) +
      '</div><p class="muted small">' + t("privacy_note") + "</p>" +
      (canWrite("settings") ? '<button class="btn" type="submit">' + t("save") + "</button>" : "") +
      "</form></section>";
    var form = document.getElementById("settings-form");
    form.addEventListener("submit", function(ev){
      ev.preventDefault();
      function val(key){ return document.getElementById("set-" + key).value; }
      function chk(key){ return document.getElementById("set-" + key).checked; }
      api("/api/settings", {method:"PATCH", body:JSON.stringify({
        business_hours:val("business_hours"), timezone:val("timezone"),
        primary_language:val("primary_language"), voice:val("voice"),
        greeting_es:val("greeting_es"), escalation_rule:val("escalation_rule"),
        retention_days:parseInt(val("retention_days"),10),
        integrations:val("integrations"),
        recordings_enabled:chk("recordings_enabled"),
        full_transcripts_enabled:chk("full_transcripts_enabled"),
        notifications_enabled:chk("notifications_enabled")
      })}).then(function(){ alert(t("save") + " ✓"); })
        .catch(function(err){ alert(err.message); });
    });
  }).catch(fail(el));
}
function viewUsers(el){
  api("/api/users").then(function(data){
    var rows = data.users.map(function(u){
      return "<tr><td>" + esc(u.name) + "</td><td class='mono'>" + esc(u.email) +
        "</td><td>" + badge(label("role", u.role), u.role==="super_admin" ? "warn" : "") +
        "</td><td>" + esc(u.department || "—") + "</td><td>" +
        badge(u.active ? t("active") : t("inactive"), u.active ? "ok" : "bad") +
        "</td></tr>";
    }).join("");
    el.innerHTML = '<p class="muted">' + t("users_note") + "</p>" +
      '<div class="card"><div class="table-wrap"><table><thead><tr><th>' + t("name") +
      "</th><th>" + t("email") + "</th><th>" + t("role") + "</th><th>" + t("department") +
      "</th><th>" + t("status") + "</th></tr></thead><tbody>" + rows +
      "</tbody></table></div></div>" +
      '<section class="card"><h3>' + t("demo_accounts") + "</h3>" +
      data.demo_accounts.map(function(a){
        return '<div class="status-row"><span class="mono">' + esc(a.email) +
          '</span><span class="mono muted">' + esc(label("role", a.role)) +
          "</span></div>";
      }).join("") + "</section>";
  }).catch(fail(el));
}
function viewAudit(el){
  api("/api/audit").then(function(data){
    var rows = data.entries.map(function(e){
      return "<tr><td class='muted small'>" + fmtDate(e.at) + "</td><td class='mono'>" +
        esc(e.user) + "</td><td>" + esc(label("role", e.role)) + "</td><td>" +
        esc(String(e.action).replace(/_/g, " ")) +
        "</td><td>" + esc(e.entity) + (e.entity_id ? " · " + esc(e.entity_id) : "") +
        "</td></tr>";
    }).join("");
    el.innerHTML = '<p class="muted">' + t("audit_note") + "</p>" +
      '<div class="card"><div class="table-wrap"><table><thead><tr><th>' + t("when") +
      "</th><th>" + t("user") + "</th><th>" + t("role") + "</th><th>" + t("action") +
      "</th><th>" + t("entity") + "</th></tr></thead><tbody>" +
      (rows || "<tr><td colspan='5'>" + t("empty") + "</td></tr>") +
      "</tbody></table></div></div>";
  }).catch(fail(el));
}

/* ================= acceso ================= */
/* Las cuentas demo NO van incrustadas: el servidor inyecta la lista solo
   si VA_DEMO_ACCOUNTS=1 (y nunca en producción); si no, queda vacía y la
   sección se oculta. */
var DEMO_ACCOUNTS = __VA_DEMO_ACCOUNTS__;
function renderDemoAccounts(){
  if (!DEMO_ACCOUNTS.length) {
    document.getElementById("demo-accounts").style.display = "none";
    return;
  }
  document.getElementById("demo-account-list").innerHTML = DEMO_ACCOUNTS.map(function(a){
    return '<button type="button" data-email="' + a[0] + '" data-password="' + a[1] + '">' +
      "<span>" + esc(label("role", a[2])) + '</span><span class="mono">' + esc(a[0]) + "</span></button>";
  }).join("");
  document.querySelectorAll("#demo-account-list button").forEach(function(btn){
    btn.addEventListener("click", function(){
      document.getElementById("login-email").value = btn.getAttribute("data-email");
      document.getElementById("login-password").value = btn.getAttribute("data-password");
      document.getElementById("login-form").requestSubmit();
    });
  });
}
renderDemoAccounts();
function enterApp(user){
  me = user;
  document.getElementById("login").style.display = "none";
  document.getElementById("app").className = "show";
  document.getElementById("side-user").textContent = user.name;
  document.getElementById("side-role").textContent = label("role", user.role) +
    (user.department ? " · " + user.department : "");
  api("/api/departments").then(function(data){
    departmentsCache = data.departments;
    show(currentView);
  }).catch(function(){ show(currentView); });
}
function signOut(){
  token = ""; me = null;
  sessionStorage.removeItem("va_token");
  document.getElementById("app").className = "";
  document.getElementById("login").style.display = "flex";
}
document.getElementById("login-form").addEventListener("submit", function(ev){
  ev.preventDefault();
  var errorEl = document.getElementById("login-error");
  errorEl.textContent = "";
  fetch("/api/auth/login", {method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({
      email:document.getElementById("login-email").value,
      password:document.getElementById("login-password").value})})
  .then(function(resp){ return resp.json().then(function(body){
    if (!resp.ok) throw new Error(body.detail || resp.status);
    return body; }); })
  .then(function(data){
    token = data.token;
    sessionStorage.setItem("va_token", token);
    enterApp(data.user);
  }).catch(function(err){ errorEl.textContent = err.message; });
});
document.getElementById("logout").addEventListener("click", function(){
  api("/api/auth/logout", {method:"POST", body:"{}"}).catch(function(){})
    .then(signOut);
});
applyI18n();
if (token){
  api("/api/auth/me").then(function(data){ enterApp(data.user); })
    .catch(function(){ signOut(); });
}
</script>
</body>
</html>
"""
