"""
Modul RAG — mengubah knowledge base menjadi embedding, menyimpannya ke FAISS,
melakukan semantic search, lalu menghasilkan jawaban menggunakan LLM.

Alur ini serupa dengan yang sudah dibangun di Assignment 3 (Semantic Search &
LLM Application) dan Sesi 11 (Building a Simple RAG System) — di assignment ini,
alur tersebut dibungkus menjadi fungsi yang dipanggil oleh router.py.

Index dibangun sekali saat aplikasi startup (lihat lifespan di main.py). Jika saat
startup gagal (misalnya API belum bisa diakses), index dibangun saat request FAQ
pertama (lazy-loading), bukan di setiap request.
"""

import asyncio
import logging
import threading
from pathlib import Path

import faiss
import numpy as np
import pandas as pd
from google.genai import types

from app.llm import EMBEDDING_MODEL, LLMError, describe_error, generate, get_client

logger = logging.getLogger(__name__)

KNOWLEDGE_BASE_PATH = Path(__file__).resolve().parent.parent / "data" / "it_helpdesk_knowledge_base.csv"
REQUIRED_COLUMNS = {"faq_id", "category", "question", "answer"}
TOP_K = 3
EMBED_BATCH_SIZE = 100  # batas jumlah teks per request embed_content

FALLBACK_ANSWER = (
    "Maaf, informasi tersebut belum tersedia di knowledge base helpdesk. "
    "Silakan hubungi tim People & IT Operations atau buat tiket IT untuk bantuan lebih lanjut."
)

_index = None
_df = None
_lock = threading.Lock()


def _document_text(row) -> str:
    """
    Satu baris FAQ = satu unit retrieval. Pertanyaan dan jawaban digabung karena
    karyawan sering memakai kata yang ada di jawaban, bukan di pertanyaan FAQ.
    """
    return f"Kategori: {row.category}\nPertanyaan: {row.question}\nJawaban: {row.answer}"


def _embed(texts: list[str], task_type: str) -> np.ndarray:
    """Embed teks dengan Gemini, lalu normalisasi L2 agar inner product = cosine similarity."""
    vectors = []
    try:
        for start in range(0, len(texts), EMBED_BATCH_SIZE):
            result = get_client().models.embed_content(
                model=EMBEDDING_MODEL,
                contents=texts[start:start + EMBED_BATCH_SIZE],
                config=types.EmbedContentConfig(task_type=task_type),
            )
            vectors.extend(e.values for e in result.embeddings)
    except LLMError:
        raise
    except Exception as e:
        raise LLMError(f"Embedding gagal ({EMBEDDING_MODEL}: {describe_error(e)})") from e

    matrix = np.array(vectors, dtype="float32")
    faiss.normalize_L2(matrix)
    return matrix


def build_index():
    """
    Bangun index FAISS dari knowledge base CSV:
    load data -> unit retrievable -> embedding -> simpan ke FAISS.
    """
    global _index, _df

    df = pd.read_csv(KNOWLEDGE_BASE_PATH)
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Kolom knowledge base tidak lengkap, hilang: {sorted(missing)}")
    df = df.dropna(subset=["question", "answer"]).reset_index(drop=True)

    documents = [_document_text(row) for row in df.itertuples(index=False)]
    vectors = _embed(documents, task_type="RETRIEVAL_DOCUMENT")

    # IndexFlatIP + vektor ternormalisasi = exact search dengan cosine similarity.
    # Untuk 31 FAQ, pencarian brute-force sudah instan dan 100% akurat.
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    if index.ntotal != len(df):
        raise RuntimeError(f"Jumlah vektor di index ({index.ntotal}) tidak sama dengan jumlah FAQ ({len(df)})")

    _index, _df = index, df
    logger.info("Index FAISS siap: %d FAQ, dimensi %d", index.ntotal, vectors.shape[1])
    return index


def is_ready() -> bool:
    return _index is not None


def _ensure_index():
    if _index is None:
        with _lock:  # cegah dua request membangun index bersamaan
            if _index is None:
                build_index()


def semantic_search(query: str, top_k: int = TOP_K) -> list[dict]:
    """
    Cari FAQ yang paling mirip maknanya dengan query.
    Mengembalikan list dict berisi data FAQ + skor cosine similarity (0-1, makin besar makin mirip).
    """
    _ensure_index()
    query_vector = _embed([query], task_type="RETRIEVAL_QUERY")
    scores, ids = _index.search(query_vector, min(top_k, _index.ntotal))

    results = []
    for score, idx in zip(scores[0], ids[0]):
        if idx == -1:
            continue
        row = _df.iloc[idx]
        results.append({
            "faq_id": int(row["faq_id"]),
            "category": row["category"],
            "question": row["question"],
            "answer": row["answer"],
            "score": round(float(score), 4),
        })
    return results


PROMPT_TEMPLATE = """PERSONA:
Kamu adalah Asisten Helpdesk internal milik tim People & IT Operations. Kamu ramah, jelas, dan to the point.

TASK:
Jawab pertanyaan karyawan HANYA berdasarkan CONTEXT di bawah.
- Gunakan FAQ yang relevan saja dan abaikan FAQ lain di CONTEXT.
- Jangan menambah informasi, angka, atau prosedur yang tidak tertulis di CONTEXT.
- Kamu tidak punya akses ke data pribadi karyawan. Jika pertanyaannya personal (misalnya "jatah cuti saya"),
  jelaskan kebijakan umumnya sesuai CONTEXT.
- Jika CONTEXT hanya menjawab sebagian pertanyaan, jawab bagian yang tertulis di CONTEXT, lalu sebutkan
  bahwa detail lainnya tidak tercantum di knowledge base.
- Jika CONTEXT sama sekali tidak memuat jawaban atas pertanyaan, balas persis dengan kalimat ini:
  "{fallback}"

CONTEXT:
{context}

FORMAT:
- Bahasa Indonesia, 1-3 kalimat, teks biasa tanpa markdown, langsung ke jawaban tanpa salam pembuka.
- Akhiri dengan baris baru "Sumber: FAQ #<id>" (pisahkan dengan koma jika lebih dari satu FAQ).
- Jangan tulis baris Sumber jika kamu memakai kalimat fallback.

PERTANYAAN KARYAWAN:
{query}"""


def build_prompt(query: str, hits: list[dict]) -> str:
    context = "\n\n".join(
        f"[FAQ #{h['faq_id']} | {h['category']}]\nPertanyaan: {h['question']}\nJawaban: {h['answer']}"
        for h in hits
    )
    return PROMPT_TEMPLATE.format(fallback=FALLBACK_ANSWER, context=context, query=query)


async def answer_from_knowledge_base(query: str) -> dict:
    """
    Fungsi yang dipanggil router.py ketika intent = 'faq'.
    Menjalankan semantic search, menyusun prompt dengan context hasil retrieval,
    lalu memanggil LLM untuk menghasilkan jawaban.

    Mengembalikan {"answer": str, "sources": [ {faq_id, category, question, score}, ... ]}.
    Melempar LLMError jika embedding atau LLM gagal.
    """
    # Panggilan SDK bersifat blocking, jadi dijalankan di thread agar event loop FastAPI
    # tetap bisa melayani request lain (pola asyncio.to_thread dari Sesi 13.4).
    hits = await asyncio.to_thread(semantic_search, query, TOP_K)
    answer = await asyncio.to_thread(generate, build_prompt(query, hits))
    sources = [{k: h[k] for k in ("faq_id", "category", "question", "score")} for h in hits]
    return {"answer": answer, "sources": sources}
