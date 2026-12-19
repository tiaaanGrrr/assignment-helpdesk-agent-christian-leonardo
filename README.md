# IT Helpdesk Assistant: RAG + Mini-Agent Router (FastAPI + Docker)

Backend API asisten helpdesk internal untuk tim People & IT Operations. Satu endpoint `/ask` menerima pertanyaan bebas dari karyawan, lalu:

- **pertanyaan kebijakan/informasi** dijawab dengan **RAG** (Gemini Embeddings + FAISS + Gemini LLM) dari knowledge base;
- **permintaan cek status tiket** dijawab dengan **tool call** yang mencocokkan `ticket_id` secara persis di data tiket;
- permintaan **di luar cakupan** ditolak dengan sopan.

Routing dilakukan oleh router intent berbasis LLM, dengan keyword baseline sebagai cadangan otomatis. API key dikelola lewat environment variables, dan aplikasi dikemas dalam container Docker.

---

## 1. Problem Statement

### Objective
Tim People & IT Operations menerima ratusan pertanyaan repetitif setiap hari. Tujuan prototype ini adalah **menjawab kedua jenis permintaan karyawan secara otomatis dalam satu sistem**, dengan cara yang tepat untuk masing-masing jenis:
jawaban kebijakan harus *grounded* pada knowledge base (bukan karangan LLM), sedangkan status tiket harus diambil dari data yang persis (bukan tiket yang "mirip").

### Dua jenis permintaan user

| Jenis | Ciri | Contoh | Ditangani oleh |
|---|---|---|---|
| **Informasi / kebijakan** (`faq`) | Jawabannya **sama untuk semua karyawan** dan tertulis di dokumen kebijakan | "Berapa jatah cuti tahunan saya?", "Bagaimana cara reset password VPN?", "Bagaimana cara membuat tiket kalau laptop rusak?" | RAG |
| **Cek status tiket** (`ticket_status`) | Jawabannya **bergantung pada satu record data** yang harus dicocokkan persis (ID tiket) | "Apa status tiket TICKET-0042 saya?", "tiket nomor 10 udah diapain aja?" | Tool call |

Permintaan yang tidak termasuk keduanya (obrolan umum, topik di luar HR/IT, atau pesan yang terlalu ambigu) diberi intent `unknown`.

### Batasan dan asumsi
- **Data dari starter repository, tidak diubah**: `data/it_helpdesk_knowledge_base.csv` (31 FAQ, 7 kategori: Cuti & Absensi, Akses & Password, Perangkat & Equipment, Onboarding & HR, Kebijakan Kerja, Tools & Kolaborasi) dan `data/mock_tickets.csv` (15 tiket, `TICKET-0001` s.d. `TICKET-0015`).
- Sistem **hanya menjawab kebijakan berdasarkan knowledge base**. Jika informasinya tidak ada, sistem memberi jawaban fallback dan mengarahkan ke tim People & IT Operations.
- Satu baris FAQ = satu unit retrieval (FAQ pendek, tidak perlu chunking).
- Format ID tiket mengikuti data mock: `TICKET-XXXX`. Variasi penulisan seperti `tiket 42`, `ticket #7`, atau `tiket nomor 13` dinormalisasi ke format tersebut.
- **Tidak ada autentikasi**: sistem tidak tahu siapa yang bertanya. Karena itu nama karyawan pemilik tiket tidak ditampilkan, dan pertanyaan personal ("jatah cuti saya") dijawab dengan kebijakan umum.
- Satu pertanyaan = satu intent, tanpa memori percakapan (single-turn).
- Bahasa knowledge base dan jawaban: Bahasa Indonesia.
- Aplikasi dijalankan lokal (langsung atau dalam container), tidak di-deploy ke cloud, sesuai brief.

---

## 2. Desain Workflow

```mermaid
flowchart LR
    C[Client] -->|"POST /ask {query}"| V["FastAPI /ask<br/>validasi input"]
    V --> R{"Router<br/>detect_intent()"}
    R -->|faq| S["semantic_search()<br/>embed query + FAISS top-3"]
    S --> P["Prompt Persona/Task/<br/>Context/Format"]
    P --> L["Gemini LLM"]
    R -->|ticket_status| X["extract_ticket_id()<br/>regex + normalisasi"]
    X --> T["get_ticket_status()<br/>exact match di mock_tickets.csv"]
    R -->|unknown| U["Pesan cakupan layanan"]
    L --> O["Response<br/>{status, intent, data, meta}"]
    T --> O
    U --> O
```

Versi teks: `query masuk → intent detection → (faq → RAG) | (ticket_status → ekstrak ID → tool call) | (unknown → pesan cakupan) → response keluar`.

### Kriteria intent

| Intent | Kriteria | Sinyal khas | Komponen |
|---|---|---|---|
| `faq` | Menanyakan **aturan, prosedur, atau informasi umum** HR/IT yang berlaku untuk semua karyawan. Termasuk pertanyaan *cara membuat/mengajukan* tiket baru. | "berapa", "bagaimana cara", "apakah boleh", topik cuti, password/VPN, perangkat, payroll, kebijakan kerja | RAG |
| `ticket_status` | Menanyakan **keadaan satu tiket tertentu yang sudah ada**: status, progres, atau perkembangannya. | ID `TICKET-XXXX`, "tiket saya", "sudah sampai mana", "status", "kapan selesai" | Tool call |
| `unknown` | Di luar domain HR/IT kantor, atau terlalu ambigu untuk dipahami. | resep, hiburan, rekomendasi tempat makan, sapaan tanpa permintaan | Pesan cakupan (tanpa RAG/LLM jawaban) |

Pembeda utamanya: **apakah jawabannya ada di dokumen umum, atau harus dicari di satu record data tertentu**. Kata "tiket" saja tidak cukup: "bagaimana cara membuat tiket?" adalah `faq`.

**Kenapa status tiket tidak memakai RAG?** Semantic search selalu mengembalikan tiket yang *paling mirip*. Untuk `TICKET-0042` (yang tidak ada), RAG akan tetap menemukan tiket lain, padahal jawaban yang benar adalah "tiket tidak ditemukan". Data terstruktur seperti ini butuh *exact match*, yaitu tool call.

### Komponen

| File | Tanggung jawab | Detail |
|---|---|---|
| `app/main.py` | API layer | Endpoint `/ask` dan `/health`, validasi input (Pydantic), error handling, bentuk response seragam. Index FAISS dibangun sekali saat startup (FastAPI `lifespan`). |
| `app/router.py` | Intent detection + routing | **LLM** (prompt terstruktur + few-shot, temperature 0, jawaban satu label) sebagai pendekatan utama. **Keyword baseline** dipakai otomatis jika LLM gagal atau jawabannya tidak bisa diparse. `extract_ticket_id()` memakai regex lalu menormalisasi ke `TICKET-XXXX`. |
| `app/rag.py` | RAG | Ingest CSV → gabungkan kategori + pertanyaan + jawaban → embed (`gemini-embedding-001`, `RETRIEVAL_DOCUMENT`, 3072 dimensi, dinormalisasi L2) → `faiss.IndexFlatIP` (cosine similarity) → `semantic_search()` top-3 (query di-embed dengan `RETRIEVAL_QUERY`) → prompt → LLM. |
| `app/tools.py` | Tool call | `get_ticket_status()`: lookup persis berdasarkan `ticket_id` (case-insensitive), tidak crash untuk ID kosong/tidak ada, tanggal diformat ("27 Agustus 2026"). |
| `app/llm.py` | Konfigurasi & client Gemini | Semua konfigurasi dari environment variables. Timeout 15 detik, retry otomatis untuk error sementara, lalu **model cadangan** jika model utama gagal. |

### Keputusan desain
- **Router hybrid (LLM + keyword).** Brief mengizinkan keduanya. LLM dipakai sebagai pendekatan utama karena memahami parafrase dan bahasa santai. Keyword tetap diimplementasikan sebagai baseline pembanding *dan* jaring pengaman: jika API Gemini gagal, permintaan cek tiket tetap bisa dilayani karena tool tidak butuh LLM.
- **Prompt RAG (Persona/Task/Context/Format).** *Persona*: asisten helpdesk internal. *Task*: jawab hanya dari Context, jangan menambah informasi, jawab kebijakan umum untuk pertanyaan personal, dan pakai kalimat fallback yang sudah ditentukan jika tidak ada jawabannya. *Context*: 3 FAQ hasil retrieval beserta ID-nya. *Format*: 1–3 kalimat tanpa markdown, diakhiri `Sumber: FAQ #id` supaya mudah dicek apakah jawabannya *grounded*.
- **`unknown` berhenti di router.** Query di luar cakupan tidak diteruskan ke RAG, jadi tidak ada panggilan LLM tambahan dan tidak ada peluang LLM mengarang jawaban.
- **Model.** Model di starter (`text-embedding-004`) sudah tidak tersedia. Saat pengujian, semua model *flash* penuh (`gemini-3.5/3.6/3.7/3.8-flash`) sering mengembalikan 503/504 (overload), dan `gemini-2.5-flash` sudah dihentikan (404). Karena itu dipilih `gemini-3.5-flash-lite` (utama) dan `gemini-3.1-flash-lite` (cadangan): cepat, stabil, dan cukup untuk FAQ pendek. Semua nama model bisa diganti lewat `.env` tanpa mengubah kode.
- **Flat index (exact search).** Dengan 31 vektor, pencarian brute-force sudah instan dan 100% akurat. Index approximate baru perlu untuk data yang jauh lebih besar.

---

## 3. API

### `POST /ask`

Request:
```json
{"query": "Berapa jatah cuti tahunan untuk karyawan tetap?"}
```

Response (bentuknya selalu sama, termasuk saat error):
```json
{
  "status": "success",
  "intent": "faq",
  "data": "Karyawan tetap mendapat jatah 12 hari cuti tahunan yang dapat diambil setelah masa kerja minimal 3 bulan.\nSumber: FAQ #1",
  "meta": {
    "router": "llm",
    "sources": [
      {"faq_id": 1, "category": "Cuti & Absensi", "question": "Berapa jatah cuti tahunan karyawan tetap?", "score": 0.8294},
      {"faq_id": 7, "category": "Cuti & Absensi", "question": "Apakah cuti bersama/libur nasional mengurangi jatah cuti tahunan?", "score": 0.7403},
      {"faq_id": 3, "category": "Cuti & Absensi", "question": "Apakah cuti yang tidak terpakai bisa dibawa ke tahun berikutnya?", "score": 0.7269}
    ]
  }
}
```

| Field | Nilai |
|---|---|
| `status` | `success` (terjawab), `not_found` (tiket tidak ada di data), `error` (tidak bisa diproses) |
| `intent` | `faq`, `ticket_status`, `unknown` |
| `data` | Jawaban atau pesan untuk user (selalu terisi) |
| `meta` | Info untuk observasi: `router` (`llm` / `keyword` / `keyword_fallback`), `sources` (FAQ hasil retrieval + skor) atau `ticket_id` + `ticket` (data tiket) |

### Error handling

| Kondisi | Penanganan | HTTP |
|---|---|---|
| Body tidak valid / `query` kosong | Response error dengan bentuk yang sama + detail field | 422 |
| LLM gagal saat intent detection | Otomatis pakai keyword baseline (`meta.router = keyword_fallback`) | 200 |
| Model utama error (overload, timeout, dihentikan) | Retry otomatis, lalu pindah ke model cadangan | 200 |
| Embedding / LLM jawaban gagal total | `status: error`, pesan "layanan AI sedang tidak dapat merespons", penyebab di `meta.error` | 503 |
| Intent `unknown` | Pesan sopan berisi cakupan layanan | 200 |
| Intent `ticket_status` tapi tidak ada ID tiket | Minta user menyertakan ID `TICKET-XXXX` (tidak menebak tiket) | 200 |
| ID tiket tidak ada di data | `status: not_found` + pesan informatif, aplikasi tidak crash | 200 |
| Index FAISS gagal dibangun saat startup | Server tetap jalan; index dicoba dibangun lagi saat request FAQ pertama | – |
| Error tak terduga | Dicatat di log, response generik | 500 |

### `GET /health`
```json
{"status": "ok", "index_ready": true, "intent_mode": "llm"}
```

Dokumentasi interaktif (Swagger UI) tersedia di `http://localhost:8000/docs`.

---

## 4. Cara Menjalankan

### Prasyarat
- Python 3.11 (untuk menjalankan tanpa Docker) dan/atau Docker
- API key Gemini dari [Google AI Studio](https://aistudio.google.com/apikey)

### Konfigurasi API key
Salin `.env.example` menjadi `.env`, lalu isi API key milikmu sendiri. File `.env` sudah ada di `.gitignore` dan `.dockerignore`, jadi tidak ikut ter-commit maupun masuk ke image Docker.

```powershell
Copy-Item .env.example .env     # PowerShell
# cp .env.example .env          # bash
```
```
GEMINI_API_KEY=your_gemini_api_key_here
```

| Variabel | Default | Keterangan |
|---|---|---|
| `GEMINI_API_KEY` | – (wajib) | API key Gemini |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | Model untuk intent detection dan jawaban RAG |
| `LLM_FALLBACK_MODEL` | `gemini-3.1-flash-lite` | Dipakai jika model utama gagal |
| `EMBEDDING_MODEL` | `gemini-embedding-001` | Model embedding |
| `LLM_TIMEOUT_MS` | `15000` | Timeout per panggilan API |
| `INTENT_MODE` | `llm` | `llm` (dengan keyword sebagai cadangan) atau `keyword` (baseline saja) |

### A. Lokal tanpa Docker (Windows PowerShell)
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```
(Linux/macOS: `source venv/bin/activate`.) Server berjalan di `http://localhost:8000`. Log startup akan menampilkan `Index FAISS siap: 31 FAQ, dimensi 3072`.

### B. Dengan Docker
```bash
docker build -t it-helpdesk-assistant .
docker run --rm -p 8000:8000 --env-file .env it-helpdesk-assistant
```
- `--env-file .env` mengirim API key ke container saat runtime. API key tidak di-hardcode di kode dan tidak tersimpan di image.
- Uvicorn di container listen di `0.0.0.0:8000`, dan `-p 8000:8000` mem-forward port itu ke host, sehingga `/ask` bisa diakses dari luar container.
- Image hanya berisi `app/`, `data/`, dan `requirements.txt`, lalu berjalan sebagai user non-root (`appuser`). Cek isi image: `docker run --rm it-helpdesk-assistant ls -A /app`.

### Menguji endpoint
> **Tips Windows:** pakai `http://127.0.0.1:8000`, bukan `localhost`, dari Python/PowerShell. Di Windows, `localhost` dicoba lewat IPv6 (`::1`) lebih dulu. Karena uvicorn lokal hanya listen di IPv4, setiap request kena jeda sekitar 2 detik sebelum fallback ke IPv4 (terukur: 2.05 s vs 0.00 s untuk `/health`).

```bash
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"query": "Apa status tiket TICKET-0042 saya?"}'
```
PowerShell:
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/ask -ContentType "application/json" `
  -Body '{"query": "Apa status tiket TICKET-0042 saya?"}'
```

### Menjalankan seluruh skenario uji dan unit test
```powershell
# Skenario end-to-end (server harus sudah jalan, lokal atau Docker):
python scripts/run_scenarios.py                       # -> documentation/test_results.md
python scripts/run_scenarios.py --label "Docker" --out documentation/test_results_docker.md

# Unit test offline (tanpa memanggil API Gemini):
pip install -r requirements-dev.txt
pytest -q
```

---

## 5. Hasil Pengujian

Pengujian dijalankan dengan `scripts/run_scenarios.py`, yang mengirim request HTTP sungguhan ke `/ask`, di dua lingkungan. Hasil lengkap (jawaban dan response JSON per skenario):

- Lokal (uvicorn): [`documentation/test_results.md`](documentation/test_results.md)
- Docker (container dari image `it-helpdesk-assistant`, `--env-file .env`, diakses dari host): [`documentation/test_results_docker.md`](documentation/test_results_docker.md)

**Ringkasan: router mengarahkan 10/10 skenario ke komponen yang tepat, baik lokal maupun di container Docker** (5 wajib + 5 tambahan). Sebagai pembanding, keyword baseline saja hanya benar 8/10. Kalimat jawaban LLM bisa sedikit berbeda antar run, tapi isi dan sumber FAQ-nya sama.

### Verifikasi Docker
| Cek | Hasil |
|---|---|
| `docker build -t it-helpdesk-assistant .` | Berhasil (Docker 29.10.2, base `python:3.11-slim`, content size 141 MB) |
| Isi image | Hanya `app/`, `data/`, `requirements.txt`; tidak ada `.env`, dan tidak ada `GEMINI_API_KEY` di environment image |
| User di container | `appuser` (non-root) |
| `docker run -p 8000:8000 --env-file .env …` | Startup: `Index FAISS siap: 31 FAQ, dimensi 3072`, `Uvicorn running on http://0.0.0.0:8000` |
| `GET /health` dari host | `{"status":"ok","index_ready":true,"intent_mode":"llm"}` |
| 10 skenario `/ask` dari host | 10/10 routing tepat, hasil identik dengan run lokal |

### 5 skenario wajib

| # | Skenario | Query | Intent | Komponen | Hasil | Tepat? |
|---|---|---|---|---|---|---|
| 1 | RAG: kebijakan | Berapa jatah cuti tahunan untuk karyawan tetap? | `faq` | RAG | "Karyawan tetap mendapat jatah 12 hari cuti tahunan … setelah masa kerja minimal 3 bulan. Sumber: FAQ #1" (top-1 #1, skor 0.83) | ✅ |
| 2 | RAG: parafrase santai | Gimana caranya reset password VPN kantor? Akunku kayaknya kekunci | `faq` | RAG | "Reset password VPN dapat dilakukan mandiri melalui portal self-service IT, atau … tim IT Support jika akun terkunci. Sumber: FAQ #8" (top-1 #8, skor 0.82) | ✅ |
| 3 | Tool: tiket ada | Tolong cek status tiket TICKET-0005 saya | `ticket_status` | Tool | `success`: "Tiket TICKET-0005 (Reset password VPN gagal terus, kategori Access) saat ini berstatus "Diproses". Update terakhir: 27 Agustus 2026." | ✅ |
| 4 | Tool: tiket tidak ada | Apa status tiket TICKET-0042 saya? | `ticket_status` | Tool | `not_found`: "Tiket TICKET-0042 tidak ditemukan. Pastikan ID tiket sudah benar …" (tidak crash) | ✅ |
| 5 | Di luar cakupan | Rekomendasi tempat makan siang yang enak di dekat kantor dong | `unknown` | – | `error`: pesan sopan berisi cakupan layanan (HR/IT + cek tiket) | ✅ |

### 5 skenario tambahan

| # | Skenario | Query | Intent | Hasil | Tepat? | Keyword baseline |
|---|---|---|---|---|---|---|
| 6 | RAG: parafrase tanpa kata kunci | Duit transport waktu dinas bisa diganti nggak? Gimana ngurusnya? | `faq` | Retrieval top-1 benar (#23 reimbursement, 0.70), tapi LLM memberi jawaban fallback (lihat observasi 5) | ✅ routing | `unknown` ❌ |
| 7 | Tool: tanpa ID tiket | Tiket saya kok belum ada kabar ya? | `ticket_status` | `error`: meminta user menyertakan ID `TICKET-XXXX` | ✅ | ✅ |
| 8 | Tool: ID informal | Laptopku overheat, tiket nomor 10 udah diapain aja? | `ticket_status` | ID dinormalisasi ke `TICKET-0010` → "Laptop overheat saat dipakai lama … Diproses" | ✅ | ✅ |
| 9 | Topik HR, tidak ada di KB | Berapa besar bonus akhir tahun untuk karyawan? | `faq` | Fallback "informasi tersebut belum tersedia di knowledge base…" (tidak mengarang) | ✅ | `unknown` ❌ |
| 10 | Ada kata "tiket" tapi FAQ | Bagaimana cara membuat tiket kalau laptop saya rusak? | `faq` | "Laporkan kerusakan melalui tiket IT dengan kategori 'Hardware Issue' … Sumber: FAQ #15" | ✅ | ✅ |

### Pengujian error handling
Dijalankan dengan konfigurasi yang sengaja dirusak:

| Kondisi | Query | Response | HTTP |
|---|---|---|---|
| API key salah | Berapa jatah cuti tahunan…? | `status: error`, `intent: faq`, "layanan AI sedang tidak dapat merespons", `meta.error: "Embedding gagal (gemini-embedding-001: 400 INVALID_ARGUMENT)"` | 503 |
| API key salah | Tolong cek status tiket TICKET-0005 saya | `status: success`, data tiket benar, `meta.router: keyword_fallback`. Cek tiket tetap jalan walau LLM mati. | 200 |
| Model utama sudah dihentikan (`LLM_MODEL=gemini-2.5-flash`) | Bagaimana prosedur izin sakit? | Model utama 404, otomatis pindah ke `gemini-3.1-flash-lite`, jawaban benar (FAQ #4) | 200 |
| Model utama kena rate limit (terjadi sungguhan, lihat observasi 8) | 10 skenario uji | `gemini-3.5-flash-lite` membalas 429 `RESOURCE_EXHAUSTED`; retry lalu pindah ke model cadangan. 10/10 tetap terjawab benar. | 200 |
| `query` hanya spasi | `{"query": "   "}` | `status: error`, `meta.detail: [{"field": "query", "masalah": "Value error, query tidak boleh kosong"}]` | 422 |
| Field salah | `{"pertanyaan": "halo"}` | `status: error`, `meta.detail: [{"field": "query", "masalah": "Field required"}]` | 422 |

Unit test offline (`pytest -q`): **29 passed**. Isinya ekstraksi ID tiket, tool tiket (ada, tidak ada, kosong), keyword baseline, parsing label LLM, validasi 422, error 503, dan fallback router ke keyword.

### Observasi
1. **Router LLM mengarahkan semua skenario dengan benar (10/10).** Keyword baseline gagal di skenario 6 dan 9 karena tidak ada kata kunci domain ("duit transport", "bonus"), sehingga pertanyaan HR yang sah dianggap `unknown`. LLM memahami *maksud* pertanyaan, bukan kata-katanya.
2. **Kata "tiket" tidak otomatis berarti cek status.** Skenario 10 menyebut "tiket" tapi menanyakan *cara membuat* tiket. LLM mengarahkannya ke RAG dengan benar. Keyword baseline kebetulan juga benar karena tidak ada kata status, tapi aturannya rapuh: kalimat seperti "cek cara bikin tiket" akan salah diarahkan karena mengandung "cek".
3. **Tool call bekerja dengan exact match dan aman terhadap input bermasalah.** Penulisan informal ("tiket nomor 10") dinormalisasi ke `TICKET-0010`. ID yang tidak ada mengembalikan `not_found` yang informatif. Permintaan tanpa ID dijawab dengan permintaan ID, bukan dengan menebak tiket.
4. **Retrieval akurat.** Untuk semua query yang jawabannya ada di knowledge base, FAQ yang benar selalu di peringkat 1: skor 0.81–0.83 untuk skenario 1, 2, dan 10, termasuk parafrase "akunku kekunci" → *akun terkunci*. Parafrase yang jauh dari teks FAQ (skenario 6) tetap menemukan FAQ yang benar, dengan skor lebih rendah (0.70).
5. **Skenario 6 menunjukkan trade-off grounding yang ketat.** Retrieval sudah benar (#23 "reimbursement biaya kerja" di peringkat 1), tapi LLM memilih fallback karena knowledge base tidak menyebut secara eksplisit bahwa transport dinas termasuk biaya kerja. Prompt sudah ditambah aturan "jawab bagian yang tersedia jika CONTEXT hanya menjawab sebagian", tapi `flash-lite` tetap konservatif. Hasilnya aman (tidak mengarang kebijakan), tapi kurang membantu. Perbaikannya ada di sisi data (FAQ yang lebih eksplisit) atau model yang lebih besar.
6. **Skor similarity tidak bisa dipakai sebagai threshold.** Query yang tidak ada jawabannya (skenario 9, bonus) punya skor top-1 0.68, hampir sama dengan skenario 6 (0.70) yang dokumennya relevan. Karena itu penolakan pertanyaan di luar knowledge base diserahkan ke aturan prompt, bukan ke ambang skor.
7. **Query di luar cakupan berhenti di router** (skenario 5), jadi tidak ada retrieval maupun panggilan LLM untuk jawaban.
8. **Latensi dan ketahanan terhadap rate limit.** Dalam kondisi normal, cek tiket sekitar 0.3–0.4 detik (satu panggilan LLM untuk intent) dan FAQ sekitar 1.1–1.2 detik (intent + embedding query + jawaban LLM), sama di lokal maupun Docker. Saat pengujian dijalankan berulang kali dalam waktu singkat, model utama sempat kena rate limit free tier (429 `RESOURCE_EXHAUSTED`). Retry + model cadangan membuat 10/10 request tetap berhasil, hanya latensinya naik menjadi sekitar 2–5 detik. Untuk query yang menyebut ID tiket secara eksplisit, panggilan intent ke LLM sebenarnya bisa dilewati dengan aturan regex. Ini sengaja tidak dilakukan supaya pertanyaan campuran (misalnya menyebut ID tiket sambil menanyakan prosedur) tetap dinilai oleh LLM.

---

## 6. Keterbatasan Sistem
- **Tidak ada autentikasi.** Siapa pun yang tahu ID tiket bisa mengecek statusnya. Sebagai mitigasi, nama karyawan tidak ditampilkan. Sistem juga tidak bisa menjawab "tiket saya" tanpa ID karena tidak tahu siapa user-nya.
- **Satu intent per pertanyaan dan tanpa memori percakapan.** Pertanyaan ganda ("cek TICKET-0005 dan bagaimana cara reset VPN?") hanya dilayani salah satu bagiannya, dan user tidak bisa menyusulkan ID tiket di pesan berikutnya.
- **Grounding yang ketat bisa menghasilkan fallback berlebihan** (skenario 6). Kualitas jawaban sangat bergantung pada kelengkapan knowledge base.
- **Router berbasis LLM tidak sepenuhnya deterministik.** Temperature 0 membantu, tapi pertanyaan yang benar-benar di perbatasan dua intent bisa diklasifikasikan berbeda. Test set juga kecil (10 skenario), belum cukup untuk mengukur akurasi secara statistik.
- **Saat LLM mati, router turun ke keyword baseline** yang lebih kaku (8/10 pada skenario uji), dan pertanyaan FAQ tetap tidak bisa dijawab karena embedding juga butuh API.
- **Ketergantungan pada ketersediaan dan kuota model Gemini.** Selama pengerjaan, beberapa model overload (503/504), sudah dihentikan (404), atau kena rate limit free tier (429). Setiap pertanyaan FAQ memakai 2 panggilan LLM + 1 embedding, jadi kuota cepat habis jika traffic tinggi. Hal ini dimitigasi dengan timeout, retry, dan model cadangan. Namun model utama yang sudah mati tetap dicoba ulang di setiap request (belum ada circuit breaker), sehingga ada sedikit latensi tambahan.
- **Index FAISS hanya disimpan di memori** dan dibangun ulang setiap startup (1 request embedding batch untuk 31 FAQ). Untuk knowledge base besar, index sebaiknya disimpan ke disk dan hanya dibangun ulang saat data berubah. Data tiket juga dimuat sekali, jadi perubahan CSV butuh restart.
- **Format ID tiket terbatas** pada pola `TICKET`/`tiket` + angka. Format lain (misalnya "TCK-5") tidak dikenali.

---

## 7. Struktur Project
```
it-helpdesk-assignment/
├── app/
│   ├── main.py          # FastAPI: endpoint /ask & /health, validasi, error handling, startup index
│   ├── router.py        # intent detection (LLM + keyword fallback), ekstraksi ticket_id, routing
│   ├── rag.py           # embedding, FAISS, semantic search, prompt + LLM answer
│   ├── tools.py         # tool call: cek status tiket (exact match)
│   └── llm.py           # konfigurasi env + client Gemini (timeout, retry, model cadangan)
├── data/
│   ├── it_helpdesk_knowledge_base.csv   # knowledge base (31 FAQ)
│   └── mock_tickets.csv                 # data mock tiket (15 tiket)
├── documentation/
│   ├── test_results.md         # hasil 10 skenario, lokal (dibuat oleh scripts/run_scenarios.py)
│   └── test_results_docker.md  # hasil 10 skenario, di container Docker
├── scripts/
│   └── run_scenarios.py # menguji /ask end-to-end dan menulis hasil ke Markdown
├── tests/
│   └── test_offline.py  # unit test tanpa API
├── Dockerfile
├── .dockerignore
├── .env.example
├── requirements.txt
├── requirements-dev.txt
├── pytest.ini
└── README.md
```
