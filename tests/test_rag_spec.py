"""Spec-gap tests: formats, document management, Spanish, classification.

Covers SPEC-CHECKLIST 9.1 (formats), 9.3 (versioning/activate/remove/
re-index/per-department), 1.5/4.1/4.2 (Spanish primary, Spanish summary),
8.1/8.2/8.4 (classification/urgency/department/missing-info).
Offline and zero-install: docx/xlsx fixtures are built with stdlib zipfile.

Run: python3 -m unittest tests.test_rag_spec -v
"""

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from voice_assistant.classify import classify_enquiry, detect_language  # noqa: E402
from voice_assistant.llm import summarize_conversation_es  # noqa: E402
from voice_assistant.rag import (  # noqa: E402
    DocumentParseError, RagIndex, RagPipeline, UnsupportedFormatError,
    UrlFetchError, build_demo_pipeline, fetch_url, read_document,
)

SAMPLE_ES = PROJECT_ROOT / "data" / "sample_docs_es"


def make_docx(path: Path, paragraphs: list[str]) -> None:
    body = "".join(
        f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = ('<?xml version="1.0"?><w:document '
           'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f"<w:body>{body}</w:body></w:document>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


def make_xlsx(path: Path) -> None:
    shared = ('<?xml version="1.0"?><sst '
              'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              "<si><t>servicio</t></si><si><t>precio</t></si>"
              "<si><t>Limpieza dental</t></si></sst>")
    sheet = ('<?xml version="1.0"?><worksheet '
             'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             "<sheetData>"
             '<row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row>'
             '<row><c t="s"><v>2</v></c><c><v>60</v></c></row>'
             "</sheetData></worksheet>")
    workbook = ('<?xml version="1.0"?><workbook '
                'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<sheets><sheet name="Precios" sheetId="1"/></sheets></workbook>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/sharedStrings.xml", shared)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/worksheets/sheet1.xml", sheet)


class FormatTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.index = RagIndex(data_dir=self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_csv_ingestion_header_aware(self):
        csv_file = self.dir / "precios.csv"
        csv_file.write_text("servicio,precio\nLimpieza dental,60\n",
                            encoding="utf-8")
        self.assertGreaterEqual(self.index.ingest_file(csv_file), 1)
        hits = self.index.relevant("precio limpieza dental")
        self.assertTrue(hits)
        self.assertIn("servicio: Limpieza dental", hits[0].text)
        self.assertIn("precio: 60", hits[0].text)

    def test_docx_ingestion_stdlib(self):
        docx = self.dir / "protocolo.docx"
        make_docx(docx, ["Protocolo de urgencias de la clínica.",
                         "El dentista de guardia atiende los sábados."])
        self.index.ingest_file(docx)
        hits = self.index.relevant("dentista de guardia sabados")
        self.assertTrue(hits)
        self.assertEqual(hits[0].source, "protocolo.docx")

    def test_xlsx_ingestion_stdlib(self):
        xlsx = self.dir / "precios.xlsx"
        make_xlsx(xlsx)
        text = read_document(xlsx)
        self.assertIn("Sheet: Precios", text)
        self.assertIn("Limpieza dental | 60", text)
        self.index.ingest_file(xlsx)
        self.assertTrue(self.index.relevant("limpieza dental precio"))

    def test_corrupt_docx_named_error(self):
        bad = self.dir / "roto.docx"
        bad.write_bytes(b"not a zip file")
        with self.assertRaises(DocumentParseError):
            read_document(bad)

    def test_unsupported_format_named_error(self):
        odd = self.dir / "datos.xyz"
        odd.write_text("hola", encoding="utf-8")
        with self.assertRaises(UnsupportedFormatError):
            read_document(odd)

    def test_url_fetch_html_strips_scripts(self):
        page = (b"<html><head><title>x</title><script>secreto()</script></head>"
                b"<body><h1>Horarios</h1><p>Abrimos a las 8:00 el lunes.</p>"
                b"</body></html>")

        class FakeResponse:
            headers = mock.Mock()
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, size=-1): return page[:size] if size and size > 0 else page
        FakeResponse.headers.get_content_charset.return_value = "utf-8"
        FakeResponse.headers.get_content_type.return_value = "text/html"
        opener = mock.Mock()
        opener.open.return_value = FakeResponse()
        with mock.patch("voice_assistant.rag._assert_public_url"), \
                mock.patch("voice_assistant.rag.urllib.request.build_opener",
                           return_value=opener):
            text = fetch_url("https://clinica.example/horarios")
        self.assertIn("Abrimos a las 8:00 el lunes.", text)
        self.assertNotIn("secreto", text)

    def test_url_fetch_offline_named_error(self):
        # Port 9 on localhost: nothing listens -> explicit named error.
        with self.assertRaises(UrlFetchError):
            fetch_url("http://127.0.0.1:9/horarios", timeout=2)
        with self.assertRaises(UnsupportedFormatError):
            fetch_url("ftp://example.com/file")


class DocumentManagementTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.index = RagIndex(data_dir=self.tmp.name)
        self.index.ingest_text(
            "La clínica abre a las 8:00 el lunes.", "horarios.md",
            department="recepcion")
        self.index.ingest_text(
            "La limpieza dental cuesta 60 euros.", "precios.md",
            department="facturacion")
        self.pipeline = RagPipeline(index=self.index, use_llm=False)

    def tearDown(self):
        self.tmp.cleanup()

    def test_versioning_bumps_on_reingest(self):
        self.assertEqual(self.index.document_info("horarios.md")["version"], 1)
        self.index.ingest_text("La clínica abre a las 9:00 el lunes.",
                               "horarios.md")
        info = self.index.document_info("horarios.md")
        self.assertEqual(info["version"], 2)
        self.assertEqual(info["department"], "recepcion")  # preserved
        result = self.pipeline.answer("¿A qué hora abre la clínica el lunes?",
                                      lang="es")
        self.assertIn("9:00", result["text"])
        self.assertNotIn("8:00", result["text"])

    def test_deactivate_excludes_from_retrieval_and_reactivate(self):
        self.index.deactivate("horarios.md")
        self.assertEqual(self.index.document_info("horarios.md")["chunks"], 0)
        result = self.pipeline.answer("¿A qué hora abre la clínica el lunes?",
                                      lang="es")
        self.assertEqual(result["mode"], "no-source")
        self.index.activate("horarios.md")
        result = self.pipeline.answer("¿A qué hora abre la clínica el lunes?",
                                      lang="es")
        self.assertEqual(result["mode"], "extractive-fallback")
        self.assertIn("8:00", result["text"])

    def test_remove_and_reindex(self):
        self.assertTrue(self.index.remove("precios.md"))
        self.assertFalse(self.index.remove("precios.md"))
        self.assertIsNone(self.index.document_info("precios.md"))
        self.assertEqual(self.index.relevant("limpieza dental euros"), [])
        self.assertGreaterEqual(self.index.reindex(), 1)

    def test_unknown_document_named_error(self):
        with self.assertRaises(KeyError):
            self.index.deactivate("no-existe.md")

    def test_department_filtered_retrieval(self):
        hits = self.index.retrieve("limpieza dental euros",
                                   department="facturacion")
        self.assertTrue(hits)
        self.assertTrue(all(h.metadata["department"] == "facturacion"
                            for h in hits))
        self.assertEqual(self.index.relevant("limpieza dental euros",
                                             department="recepcion"), [])

    def test_registry_persistence_roundtrip(self):
        self.index.ingest_text("La clínica abre a las 9:00 el lunes.",
                               "horarios.md")
        self.index.deactivate("precios.md")
        self.index.save()
        reloaded = RagIndex(data_dir=self.tmp.name)
        self.assertTrue(reloaded.load())
        self.assertEqual(reloaded.document_info("horarios.md")["version"], 2)
        self.assertFalse(reloaded.document_info("precios.md")["active"])
        self.assertEqual(reloaded.relevant("limpieza dental euros"), [])


class SpanishTestCase(unittest.TestCase):
    def setUp(self):
        self.pipeline = build_demo_pipeline(use_llm=False, lang="es")

    def test_spanish_sample_docs_grounded(self):
        result = self.pipeline.answer("¿A qué hora abre la clínica el lunes?",
                                      lang="es")
        self.assertEqual(result["mode"], "extractive-fallback")
        self.assertIn("8:00", result["text"])
        self.assertEqual(result["citations"][0]["source"], "horarios.md")

    def test_spanish_insurance_and_csv(self):
        result = self.pipeline.answer(
            "¿Qué seguros médicos acepta la clínica?", lang="es")
        self.assertIn("Sanitas", result["text"])
        self.assertEqual(result["citations"][0]["source"], "seguros.md")
        hits = self.pipeline.index.relevant("precio revision limpieza dental")
        self.assertTrue(hits)

    def test_spanish_no_source_message(self):
        result = self.pipeline.answer("¿Cuál es la capital de Francia?",
                                      lang="es")
        self.assertEqual(result["mode"], "no-source")
        self.assertIn("No he encontrado ninguna fuente relevante",
                      result["text"])
        self.assertEqual(result["citations"], [])

    def test_summary_always_spanish(self):
        summary = summarize_conversation_es([
            {"role": "user", "text": "I want to book an appointment"},
            {"role": "assistant", "text": "Of course, I can help."},
        ])
        self.assertTrue(summary.startswith("Resumen de la conversación:"))
        self.assertIn("Motivo principal", summary)
        self.assertIn("Intervenciones registradas", summary)
        self.assertIn("no se registró contenido",
                      summarize_conversation_es([]))


class ClassifyTestCase(unittest.TestCase):
    def test_spanish_categories(self):
        cases = {
            "Quiero reservar una cita para el lunes": "appointment",
            "¿Cuánto cuesta la limpieza? ¿Aceptan seguro médico?": "billing",
            "Quiero poner una queja, el servicio fue pésimo": "complaint",
            "Tengo un dolor fuerte y sangrado, es urgente": "urgent",
            "¿Cuál es el horario de apertura el sábado?": "general",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                result = classify_enquiry(text)
                self.assertEqual(result.category, expected)
                self.assertEqual(result.language, "es")

    def test_english_categories(self):
        self.assertEqual(classify_enquiry(
            "I need to book an appointment tomorrow").category, "appointment")
        self.assertEqual(classify_enquiry(
            "Why was I charged twice on my invoice?").category, "billing")
        self.assertEqual(classify_enquiry(
            "This is unacceptable, I want to complain").category, "complaint")
        self.assertEqual(classify_enquiry(
            "What are your opening hours?").category, "general")

    def test_urgency_and_escalation(self):
        urgent = classify_enquiry("Es una emergencia, no puedo respirar")
        self.assertEqual(urgency := urgent.urgency, "urgent")
        self.assertTrue(urgent.needs_human)
        self.assertEqual(urgent.department, "urgencias")
        human = classify_enquiry("Quiero hablar con una persona, por favor")
        self.assertTrue(human.needs_human)
        soon = classify_enquiry("Necesito una cita hoy mismo, cuanto antes")
        self.assertEqual(soon.urgency, "high")

    def test_department_identification(self):
        self.assertEqual(classify_enquiry(
            "Me duele una muela, necesito un dentista").department,
            "odontologia")
        self.assertEqual(classify_enquiry(
            "I need to book an appointment for my child").department,
            "pediatria")
        self.assertEqual(classify_enquiry(
            "Tengo una duda con la factura y el cobro").department,
            "facturacion")

    def test_missing_info_detection(self):
        bare = classify_enquiry("Quiero una cita")
        self.assertEqual(bare.missing_info,
                         ["nombre", "telefono", "fecha_hora", "motivo"])
        complete = classify_enquiry(
            "Quiero reservar una cita para el lunes a las 10:00 para una "
            "limpieza, me llamo Ana, mi teléfono es 612 345 678")
        self.assertEqual(complete.missing_info, [])
        billing = classify_enquiry("Me han cobrado dos veces la factura")
        self.assertEqual(billing.missing_info, ["numero_factura"])

    def test_language_detection_and_audit_trail(self):
        self.assertEqual(detect_language("Quiero una cita, gracias"), "es")
        self.assertEqual(detect_language("I want an appointment, please"), "en")
        result = classify_enquiry("Quiero reservar una cita")
        self.assertIn("appointment", result.matched_keywords)
        self.assertGreater(result.confidence, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
