"""
Modul Tools — fungsi-fungsi "aksi" yang dipanggil router ketika intent
BUKAN pertanyaan informasi/kebijakan, melainkan permintaan spesifik
yang butuh pengecekan data langsung (bukan retrieval semantik).

Pola ini mengikuti konsep Tool Integration di Sesi 12.3.

Kenapa bukan RAG? Status tiket adalah data terstruktur yang harus dicocokkan
secara persis (exact match pada ticket_id). Semantic search akan mengembalikan
tiket yang "mirip", padahal yang dibutuhkan adalah tiket yang tepat atau
jawaban tegas bahwa tiket tidak ada.
"""

from datetime import date
from functools import lru_cache
from pathlib import Path

import pandas as pd

MOCK_TICKETS_PATH = Path(__file__).resolve().parent.parent / "data" / "mock_tickets.csv"

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni",
         "Juli", "Agustus", "September", "Oktober", "November", "Desember"]


@lru_cache(maxsize=1)
def _load_tickets() -> pd.DataFrame:
    """Muat data tiket sekali lalu simpan di memori. ticket_id dinormalisasi ke huruf besar."""
    df = pd.read_csv(MOCK_TICKETS_PATH, dtype=str).fillna("")
    df["ticket_id"] = df["ticket_id"].str.strip().str.upper()
    return df.drop_duplicates("ticket_id", keep="last").set_index("ticket_id")


def _format_date(value: str) -> str:
    try:
        d = date.fromisoformat(value)
    except ValueError:
        return value
    return f"{d.day} {BULAN[d.month - 1]} {d.year}"


def get_ticket_status(ticket_id: str | None) -> dict:
    """
    Mencari status tiket berdasarkan ticket_id pada data mock_tickets.csv.

    Mengembalikan dict:
      found   : True jika tiket ada
      message : kalimat jawaban untuk user (selalu terisi, termasuk saat tidak ditemukan)
      ticket  : data tiket (ticket_id, category, subject, status, last_update) atau None

    Nama karyawan sengaja tidak ikut dikembalikan: sistem belum punya autentikasi,
    jadi siapa pun yang tahu ID tiket bisa mengeceknya.
    """
    tid = (ticket_id or "").strip().upper()
    if not tid:
        return {
            "found": False,
            "message": "ID tiket belum disebutkan. Sertakan ID dengan format TICKET-XXXX, misalnya TICKET-0001.",
            "ticket": None,
        }

    tickets = _load_tickets()
    if tid not in tickets.index:
        return {
            "found": False,
            "message": (f"Tiket {tid} tidak ditemukan. Pastikan ID tiket sudah benar (format TICKET-XXXX) "
                        "atau hubungi tim IT Support jika tiket Anda belum terdaftar."),
            "ticket": None,
        }

    row = tickets.loc[tid]
    ticket = {
        "ticket_id": tid,
        "category": row["category"],
        "subject": row["subject"],
        "status": row["status"],
        "last_update": row["last_update"],
    }
    message = (f"Tiket {tid} ({row['subject']}, kategori {row['category']}) saat ini berstatus "
               f"\"{row['status']}\". Update terakhir: {_format_date(row['last_update'])}.")
    return {"found": True, "message": message, "ticket": ticket}
