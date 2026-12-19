"""
Entry point aplikasi FastAPI — IT Helpdesk Assistant.

Alur endpoint utama:
  1. Menerima pertanyaan/permintaan dari user
  2. Meneruskan ke router (router.py) untuk menentukan intent
  3. Router memanggil RAG (rag.py) atau tool (tools.py) sesuai intent
  4. Mengembalikan response terstruktur ke client

Bentuk response selalu sama, termasuk saat error:
  {"status": "success" | "not_found" | "error",
   "intent": "faq" | "ticket_status" | "unknown",
   "data":   "<jawaban atau pesan untuk user>",
   "meta":   {...} | null}

Jalankan dari root project:
    uvicorn app.main:app --reload
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from app import rag
from app.llm import LLMError
from app.router import INTENT_MODE, handle_query

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Bangun index FAISS sekali saat startup, bukan di setiap request.
    # Jika gagal (API key salah, jaringan putus), server tetap jalan: index
    # akan dicoba dibangun lagi saat request FAQ pertama.
    try:
        await asyncio.to_thread(rag.build_index)
    except Exception as e:
        logger.warning("Index FAISS belum bisa dibangun saat startup (%s). Akan dicoba lagi saat request FAQ.", e)
    yield


app = FastAPI(
    title="IT Helpdesk Assistant API",
    description="Asisten helpdesk internal: RAG untuk pertanyaan kebijakan, tool call untuk cek status tiket.",
    version="1.0.0",
    lifespan=lifespan,
)


class AskRequest(BaseModel):
    query: str = Field(..., max_length=1000, examples=["Berapa jatah cuti tahunan karyawan tetap?"])

    @field_validator("query")
    @classmethod
    def query_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("query tidak boleh kosong")
        return value


class AskResponse(BaseModel):
    status: Literal["success", "not_found", "error"]
    intent: Literal["faq", "ticket_status", "unknown"]
    data: str
    meta: dict[str, Any] | None = None


def error_response(status_code: int, message: str, intent: str = "unknown", meta: dict | None = None):
    """Response error dengan bentuk yang sama seperti response sukses."""
    body = AskResponse(status="error", intent=intent, data=message, meta=meta)
    return JSONResponse(status_code=status_code, content=body.model_dump())


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    problems = [
        {"field": ".".join(str(p) for p in err["loc"][1:]) or "body", "masalah": err["msg"]}
        for err in exc.errors()
    ]
    return error_response(422, 'Input tidak sesuai format. Kirim JSON {"query": "<pertanyaan>"}.',
                          meta={"detail": problems})


@app.get("/health")
async def health():
    """Endpoint sederhana untuk memastikan service berjalan."""
    return {"status": "ok", "index_ready": rag.is_ready(), "intent_mode": INTENT_MODE}


@app.post(
    "/ask",
    response_model=AskResponse,
    responses={
        422: {"model": AskResponse, "description": "Input tidak valid (misalnya query kosong)"},
        503: {"model": AskResponse, "description": "LLM / embedding gagal merespons"},
        500: {"model": AskResponse, "description": "Error internal tak terduga"},
    },
)
async def ask(request: AskRequest):
    """
    Endpoint utama. Menerima pertanyaan bebas dari user (bisa berupa
    pertanyaan informasi/kebijakan ATAU permintaan cek status tiket),
    lalu meneruskannya ke router untuk diproses.
    """
    try:
        result = await handle_query(request.query)
    except LLMError as e:
        logger.error("LLM gagal: %s", e)
        return error_response(
            503,
            "Maaf, layanan AI sedang tidak dapat merespons. Silakan coba beberapa saat lagi.",
            intent=e.intent,
            meta={"error": str(e)},
        )
    except Exception:
        logger.exception("Error tak terduga saat memproses query")
        return error_response(500, "Terjadi kesalahan internal pada server.")
    return AskResponse(**result)
