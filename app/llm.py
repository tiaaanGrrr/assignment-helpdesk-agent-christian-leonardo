"""
Konfigurasi dan client Gemini yang dipakai bersama oleh rag.py dan router.py.

Semua nilai sensitif atau yang bisa berubah dibaca dari environment variables.
Saat dijalankan lokal, nilainya diambil dari file .env (python-dotenv). Di Docker,
nilainya dikirim lewat `docker run --env-file .env`. Tidak ada API key di dalam kode.
"""

import logging
import os
from functools import lru_cache

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

load_dotenv()

logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
LLM_MODEL = os.getenv("LLM_MODEL", "gemini-3.5-flash-lite")
LLM_FALLBACK_MODEL = os.getenv("LLM_FALLBACK_MODEL", "gemini-3.1-flash-lite")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "gemini-embedding-001")
LLM_TIMEOUT_MS = int(os.getenv("LLM_TIMEOUT_MS", "15000"))


class LLMError(Exception):
    """API Gemini (LLM atau embedding) gagal merespons, termasuk setelah retry dan model cadangan."""

    intent = "unknown"  # diisi router supaya response error tetap menyebut intent-nya


@lru_cache(maxsize=1)
def get_client() -> genai.Client:
    """Client dibuat sekali, saat pertama dipakai, supaya aplikasi tetap bisa start tanpa API key."""
    if not GEMINI_API_KEY:
        raise LLMError("GEMINI_API_KEY belum diset. Salin .env.example menjadi .env lalu isi API key.")
    return genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(
            timeout=LLM_TIMEOUT_MS,
            # Retry otomatis untuk error sementara (429, 5xx), dengan exponential backoff.
            retry_options=types.HttpRetryOptions(attempts=2, initial_delay=1.0, max_delay=4.0),
        ),
    )


def describe_error(e: Exception) -> str:
    """Ringkas exception menjadi satu baris pendek untuk log dan response."""
    if isinstance(e, errors.APIError):
        return f"{e.code} {e.status}"
    return type(e).__name__


def generate(prompt: str, temperature: float = 0.2) -> str:
    """
    Panggil LLM dan kembalikan teks jawabannya.

    Model utama dicoba lebih dulu. Jika gagal (overload, kuota, timeout, respons kosong),
    model cadangan dicoba. Jika keduanya gagal, LLMError dilempar ke pemanggil.
    """
    client = get_client()
    failures = []
    for model in dict.fromkeys(m for m in (LLM_MODEL, LLM_FALLBACK_MODEL) if m):
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=temperature),
            )
            text = (response.text or "").strip()
            if text:
                return text
            failures.append(f"{model}: respons kosong")
        except Exception as e:  # semua jenis kegagalan diperlakukan sama: coba model berikutnya
            failures.append(f"{model}: {describe_error(e)}")
            logger.warning("LLM %s gagal: %s", model, describe_error(e))
    raise LLMError("LLM gagal merespons (" + "; ".join(failures) + ")")
