"""
Unit test yang tidak memanggil API Gemini: ekstraksi ticket_id, tool cek tiket,
keyword baseline, dan error handling endpoint /ask.

Jalankan dari root project:
    pytest -q
"""

import pytest
from fastapi.testclient import TestClient

from app import main, router
from app.llm import LLMError
from app.router import extract_ticket_id, keyword_intent, parse_intent
from app.tools import get_ticket_status


@pytest.mark.parametrize("query, expected", [
    ("Apa status tiket TICKET-0042 saya?", "TICKET-0042"),
    ("cek ticket-0005 dong", "TICKET-0005"),
    ("tiket 13 udah sampai mana?", "TICKET-0013"),
    ("tiket nomor 7 gimana?", "TICKET-0007"),
    ("tiket no. 9 sudah selesai?", "TICKET-0009"),
    ("status TICKET0010", "TICKET-0010"),
    ("tiket #2 statusnya apa", "TICKET-0002"),
    ("tiket saya kok belum selesai?", None),
    ("berapa jatah cuti tahunan?", None),
])
def test_extract_ticket_id(query, expected):
    assert extract_ticket_id(query) == expected


def test_ticket_found():
    result = get_ticket_status("TICKET-0005")
    assert result["found"] is True
    assert result["ticket"]["status"] == "Diproses"
    assert "27 Agustus 2026" in result["message"]
    assert "employee_name" not in result["ticket"]


def test_ticket_lowercase_id():
    assert get_ticket_status(" ticket-0001 ")["found"] is True


@pytest.mark.parametrize("ticket_id", ["TICKET-0042", "TICKET-9999", "", None])
def test_ticket_not_found_does_not_crash(ticket_id):
    result = get_ticket_status(ticket_id)
    assert result["found"] is False
    assert result["ticket"] is None
    assert result["message"]


@pytest.mark.parametrize("query, expected", [
    ("Berapa jatah cuti tahunan karyawan tetap?", "faq"),
    ("Bagaimana cara reset password VPN?", "faq"),
    ("Apa status tiket TICKET-0042 saya?", "ticket_status"),
    ("tiket saya statusnya apa ya?", "ticket_status"),
    ("Bagaimana cara mengajukan tiket untuk laptop rusak?", "faq"),
    ("Rekomendasi film yang bagus dong", "unknown"),
])
def test_keyword_intent(query, expected):
    assert keyword_intent(query) == expected


@pytest.mark.parametrize("raw, expected", [
    ("faq", "faq"),
    ("ticket_status\n", "ticket_status"),
    ("Label: `unknown`.", "unknown"),
    ("saya tidak yakin", None),
])
def test_parse_intent(raw, expected):
    assert parse_intent(raw) == expected


# --- Endpoint /ask (lifespan tidak dijalankan, jadi tidak ada panggilan ke Gemini) ---

client = TestClient(main.app)


def test_ask_rejects_blank_query():
    response = client.post("/ask", json={"query": "   "})
    assert response.status_code == 422
    assert response.json()["status"] == "error"


def test_ask_rejects_missing_field():
    response = client.post("/ask", json={"pertanyaan": "halo"})
    assert response.status_code == 422


def test_ask_returns_503_when_llm_fails(monkeypatch):
    async def failing_handle_query(query):
        error = LLMError("LLM gagal merespons (simulasi)")
        error.intent = "faq"
        raise error

    monkeypatch.setattr(main, "handle_query", failing_handle_query)
    response = client.post("/ask", json={"query": "Berapa jatah cuti?"})
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "error" and body["intent"] == "faq"


def test_intent_falls_back_to_keyword_when_llm_fails(monkeypatch):
    def failing_generate(prompt, temperature=0.2):
        raise LLMError("simulasi")

    monkeypatch.setattr(router, "INTENT_MODE", "llm")
    monkeypatch.setattr(router, "generate", failing_generate)
    response = client.post("/ask", json={"query": "Tolong cek status tiket TICKET-0001"})
    body = response.json()
    assert response.status_code == 200
    assert body["intent"] == "ticket_status"
    assert body["meta"]["router"] == "keyword_fallback"
    assert body["status"] == "success"
