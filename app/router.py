"""
Router — menentukan apakah query user butuh RAG (informasi/kebijakan)
atau tool call (aksi spesifik, misal cek status tiket).

Pola ini mengikuti workflow router yang sudah dipelajari di Sesi 12.4:
  user input -> intent detection -> jika butuh data -> retrieval (RAG)
                                  -> jika butuh aksi -> tool call

Intent detection memakai dua lapis:
  1. LLM (structured prompt, Sesi 10.1) sebagai pendekatan utama, karena bisa
     memahami parafrase dan bahasa santai.
  2. Keyword baseline sebagai cadangan otomatis jika LLM gagal merespons,
     sehingga router tetap bekerja walau API Gemini bermasalah.
Mode bisa dipaksa ke keyword saja dengan INTENT_MODE=keyword (untuk perbandingan).
"""

import asyncio
import logging
import os
import re

from app.llm import LLMError, generate
from app.rag import answer_from_knowledge_base
from app.tools import get_ticket_status

logger = logging.getLogger(__name__)

INTENT_MODE = os.getenv("INTENT_MODE", "llm").strip().lower()
VALID_INTENTS = ("faq", "ticket_status", "unknown")

UNKNOWN_MESSAGE = (
    "Maaf, saya belum bisa membantu permintaan tersebut. Saya dapat menjawab pertanyaan seputar "
    "kebijakan HR & IT (cuti, password/VPN, akses sistem, perangkat kerja, payroll, kebijakan kerja) "
    "atau mengecek status tiket dengan ID seperti TICKET-0001."
)
MISSING_TICKET_ID_MESSAGE = (
    "Untuk mengecek status tiket, sertakan ID tiket dengan format TICKET-XXXX (contoh: TICKET-0001)."
)

# Menangkap "TICKET-0042", "ticket 42", "tiket #7", "tiket nomor 13", "TICKET0005", dst.
TICKET_ID_PATTERN = re.compile(
    r"\b(?:ticket|tiket)\s*[-_#:]?\s*(?:no\.?|nomor|number|id)?\s*[-_#:]?\s*(\d{1,6})\b",
    re.IGNORECASE,
)

# --- Keyword baseline -------------------------------------------------------
TICKET_WORDS = re.compile(r"\b(?:tiket|ticket)", re.IGNORECASE)
STATUS_WORDS = re.compile(
    r"\b(?:status|progres|progress|sampai mana|udah sampai|sudah sampai|kapan selesai|selesai belum|"
    r"sudah selesai|udah selesai|diproses|update|kabar|cek|lacak|tracking)",
    re.IGNORECASE,
)
# Kata kunci domain diambil dari kategori dan isi knowledge base.
FAQ_KEYWORDS = re.compile(
    r"\b(?:cuti|izin|sakit|absen|libur|password|passwd|vpn|login|log in|email|akses|akun|"
    r"laptop|perangkat|komputer|monitor|mouse|keyboard|hardware|software|aplikasi|install|instal|"
    r"gaji|payroll|slip|rekening|asuransi|reimburse|lembur|hybrid|wfh|wfo|kerja dari rumah|jam kerja|"
    r"onboarding|karyawan baru|resign|atasan|hr\b|slack|google|meet|workspace|pelatihan|training|"
    r"kebijakan|melahirkan|paternity|maternity)",
    re.IGNORECASE,
)


def keyword_intent(query: str) -> str:
    """Baseline sederhana berbasis keyword. Tidak butuh API, tapi kaku terhadap parafrase."""
    if TICKET_ID_PATTERN.search(query):
        return "ticket_status"
    if TICKET_WORDS.search(query) and STATUS_WORDS.search(query):
        return "ticket_status"
    if FAQ_KEYWORDS.search(query):
        return "faq"
    return "unknown"


# --- LLM intent detection ---------------------------------------------------
INTENT_PROMPT = """Kamu adalah router untuk asisten helpdesk internal tim People & IT Operations.
Klasifikasikan PESAN karyawan ke dalam SATU label berikut:

faq           - pertanyaan informasi, kebijakan, atau prosedur umum HR/IT: cuti & absensi, password/VPN/akses sistem,
                perangkat kerja, onboarding, gaji & reimbursement, asuransi, kebijakan kerja (hybrid, jam kerja, lembur),
                tools kolaborasi. Termasuk pertanyaan cara membuat atau mengajukan tiket baru.
ticket_status - meminta cek status, progres, atau perkembangan tiket helpdesk TERTENTU yang sudah dibuat
                (biasanya menyebut ID seperti TICKET-0042, atau menyebut "tiket saya").
unknown       - di luar topik HR/IT kantor (obrolan umum, hiburan, resep, berita, dll.), atau terlalu ambigu untuk dipahami.

Contoh:
PESAN: apakah boleh WFH di hari Jumat? -> faq
PESAN: gimana caranya minta monitor tambahan? -> faq
PESAN: tolong cek TICKET-0007 -> ticket_status
PESAN: laporan saya ke tim IT kemarin sudah sampai mana ya, tiketnya TICKET-0003 -> ticket_status
PESAN: siapa juara piala dunia terakhir? -> unknown

Jawab HANYA dengan satu label (faq, ticket_status, atau unknown) tanpa penjelasan.

PESAN: {query}"""


def parse_intent(text: str) -> str | None:
    """Ambil label pertama yang valid dari jawaban LLM. None jika tidak ada label yang dikenali."""
    match = re.search(r"ticket_status|faq|unknown", (text or "").lower())
    return match.group(0) if match else None


async def detect_intent(query: str) -> tuple[str, str]:
    """
    Menentukan intent dari query user. Mengembalikan (intent, metode), dengan intent salah satu:
      - "faq"           -> pertanyaan informasi/kebijakan, arahkan ke RAG
      - "ticket_status" -> permintaan cek status tiket, arahkan ke tool call
      - "unknown"       -> di luar cakupan / ambigu
    dan metode: "llm", "keyword", atau "keyword_fallback" (LLM gagal, keyword dipakai).
    """
    if INTENT_MODE == "keyword":
        return keyword_intent(query), "keyword"

    try:
        raw = await asyncio.to_thread(generate, INTENT_PROMPT.format(query=query), 0.0)
    except LLMError as e:
        logger.warning("Intent detection via LLM gagal, memakai keyword baseline: %s", e)
        return keyword_intent(query), "keyword_fallback"

    intent = parse_intent(raw)
    if intent is None:
        logger.warning("Jawaban LLM untuk intent tidak dikenali (%r), memakai keyword baseline", raw)
        return keyword_intent(query), "keyword_fallback"
    return intent, "llm"


def extract_ticket_id(query: str) -> str | None:
    """
    Ekstrak ticket_id dari teks query dan normalisasi ke format 'TICKET-XXXX'
    (format pada mock_tickets.csv). Contoh: "tiket 42" -> "TICKET-0042".
    Mengembalikan None jika tidak ada ID tiket di dalam query.
    """
    match = TICKET_ID_PATTERN.search(query)
    if not match:
        return None
    return f"TICKET-{int(match.group(1)):04d}"


async def handle_query(query: str) -> dict:
    """
    Fungsi utama yang dipanggil oleh endpoint /ask.
    Menjalankan intent detection, lalu merutekan ke RAG atau tool call yang sesuai.

    status: "success" (terjawab), "not_found" (tiket tidak ada), atau "error" (tidak bisa diproses).
    meta  : informasi tambahan untuk observasi (metode router, sumber FAQ, data tiket).
    """
    intent, method = await detect_intent(query)
    meta = {"router": method}
    logger.info("intent=%s via %s | query=%r", intent, method, query)

    if intent == "ticket_status":
        ticket_id = extract_ticket_id(query)
        meta["ticket_id"] = ticket_id
        if ticket_id is None:
            return {"status": "error", "intent": "ticket_status", "data": MISSING_TICKET_ID_MESSAGE, "meta": meta}
        result = get_ticket_status(ticket_id)
        meta["ticket"] = result["ticket"]
        return {
            "status": "success" if result["found"] else "not_found",
            "intent": "ticket_status",
            "data": result["message"],
            "meta": meta,
        }

    if intent == "faq":
        try:
            result = await answer_from_knowledge_base(query)
        except LLMError as e:
            e.intent = "faq"
            raise
        meta["sources"] = result["sources"]
        return {"status": "success", "intent": "faq", "data": result["answer"], "meta": meta}

    return {"status": "error", "intent": "unknown", "data": UNKNOWN_MESSAGE, "meta": meta}
