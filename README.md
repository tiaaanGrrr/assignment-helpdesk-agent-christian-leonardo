# IT Helpdesk Assistant

Assignment 4 AI Engineering Bootcamp: End-to-End RAG & AI Agent Development.

Ini prototype backend untuk asisten helpdesk internal tim People & IT Operations. Karyawan cukup mengirim pertanyaan ke satu endpoint, yaitu `/ask`. Kalau isinya pertanyaan kebijakan (cuti, password VPN, laptop, dan sejenisnya), sistem menjawab pakai RAG dari knowledge base. Kalau isinya minta cek status tiket, sistem mengambil datanya langsung dari data tiket lewat tool call. Aplikasinya dibuat dengan FastAPI, memakai Gemini API dan FAISS, dan bisa dijalankan di Docker.

## Problem statement

Tim People & IT Operations setiap hari menerima ratusan pertanyaan yang isinya itu-itu saja. Tujuan prototype ini adalah menjawab pertanyaan tersebut secara otomatis dalam satu sistem, tanpa mencampur dua jenis permintaan yang sebenarnya butuh cara penanganan berbeda.

Jenis permintaan yang ditangani:

1. Pertanyaan informasi atau kebijakan (intent `faq`). Jawabannya sama untuk semua karyawan dan sudah tertulis di knowledge base. Contoh: "Berapa jatah cuti tahunan saya?" atau "Bagaimana cara reset password VPN?". Ini dijawab dengan RAG.
2. Permintaan cek status tiket (intent `ticket_status`). Jawabannya tergantung satu data tiket tertentu, jadi harus dicocokkan persis berdasarkan ID. Contoh: "Apa status tiket TICKET-0042 saya?" atau "tiket nomor 10 udah diapain aja?". Ini dijawab dengan tool call.

Pertanyaan di luar dua hal itu, misalnya minta rekomendasi tempat makan, diberi intent `unknown` dan dijawab dengan pesan bahwa pertanyaannya di luar cakupan.

Batasan dan asumsi yang saya pakai:

- Data yang dipakai hanya dari starter repository dan tidak diubah: 31 FAQ di `data/it_helpdesk_knowledge_base.csv` (6 kategori) dan 15 tiket di `data/mock_tickets.csv` (TICKET-0001 sampai TICKET-0015).
- Jawaban kebijakan hanya boleh berasal dari knowledge base. Kalau informasinya tidak ada, sistem bilang informasinya belum tersedia dan mengarahkan ke tim People & IT Operations.
- Satu baris FAQ dianggap satu dokumen. FAQ-nya pendek, jadi tidak perlu chunking.
- Format ID tiket mengikuti data mock, yaitu `TICKET-XXXX`. Penulisan lain seperti "tiket 42" atau "ticket #7" diubah ke format itu.
- Belum ada login, jadi sistem tidak tahu siapa yang bertanya. Karena itu nama pemilik tiket tidak ditampilkan, dan pertanyaan seperti "jatah cuti saya" dijawab dengan kebijakan umumnya.
- Setiap pertanyaan diproses sendiri-sendiri, tidak ada memori percakapan.
- Aplikasi cukup dijalankan lokal (langsung atau di container), tidak di-deploy ke cloud.

## Desain workflow

```
POST /ask {"query": "..."}
  -> validasi input
  -> deteksi intent (LLM, kalau gagal pakai keyword)
       faq           -> semantic search di FAISS (top 3) -> susun prompt -> Gemini -> jawaban
       ticket_status -> ambil ticket_id dari kalimat -> cari di mock_tickets.csv -> status tiket
       unknown       -> pesan di luar cakupan
  -> response {status, intent, data, meta}
```

### Kriteria intent

Pembedanya saya buat sederhana: apakah jawabannya ada di dokumen kebijakan yang berlaku untuk semua orang, atau harus dicari di satu data tiket tertentu.

- `faq`: pertanyaan tentang aturan, prosedur, atau informasi umum HR dan IT, seperti cuti, password dan VPN, akses sistem, perangkat kerja, payroll, kebijakan kerja, dan tools kantor. Pertanyaan "bagaimana cara membuat tiket" juga masuk sini, karena yang ditanya prosedurnya, bukan tiket tertentu.
- `ticket_status`: menanyakan status atau perkembangan tiket yang sudah ada. Biasanya ada ID seperti TICKET-0042 atau kata "tiket saya".
- `unknown`: topik di luar HR dan IT kantor, atau kalimat yang terlalu ambigu.

Status tiket sengaja tidak pakai RAG. Semantic search selalu mengembalikan dokumen yang paling mirip, jadi untuk TICKET-0042 yang tidak ada di data, RAG tetap akan mengembalikan tiket lain. Jawaban yang benar adalah tiketnya tidak ditemukan, dan itu hanya bisa didapat dengan pencocokan persis.

### Implementasi

Router (`app/router.py`) memakai LLM untuk klasifikasi intent. Prompt-nya berisi definisi tiga label dan beberapa contoh, temperature 0, dan LLM diminta menjawab satu kata saja. Saya juga membuat versi keyword sebagai baseline. Versi ini dipakai otomatis kalau panggilan LLM gagal atau jawabannya tidak bisa dibaca, jadi cek tiket tetap jalan walaupun API Gemini sedang bermasalah. ID tiket diambil pakai regex, lalu diubah jadi format `TICKET-XXXX`.

RAG (`app/rag.py`) menggabungkan kategori, pertanyaan, dan jawaban tiap FAQ jadi satu teks, lalu di-embed dengan `gemini-embedding-001`. Vektornya dinormalisasi dan disimpan di `faiss.IndexFlatIP`, jadi skornya berupa cosine similarity. Index dibangun sekali saat aplikasi start, bukan di setiap request. Untuk tiap pertanyaan diambil 3 FAQ teratas, lalu dimasukkan ke prompt dengan susunan Persona, Task, Context, dan Format. Persona-nya asisten helpdesk internal, task-nya menjawab hanya dari context, context-nya 3 FAQ tadi, dan format jawabannya 1 sampai 3 kalimat yang diakhiri "Sumber: FAQ #id" supaya gampang dicek.

Tool (`app/tools.py`) mencari tiket berdasarkan ID di `mock_tickets.csv`. Kalau ID kosong atau tidak ada di data, fungsi ini mengembalikan pesan biasa dan tidak melempar error.

`app/main.py` berisi endpoint `/ask` dan `/health`, validasi input, dan error handling. Konfigurasi API key dan nama model ada di `app/llm.py`, semuanya dibaca dari environment variable.

Soal model, model di starter (`text-embedding-004`) sudah tidak bisa dipakai. Waktu saya coba, model flash biasa (versi 3.5 sampai 3.8) sering error 503 atau 504 karena overload, dan `gemini-2.5-flash` sudah dihentikan. Jadi saya pakai `gemini-3.5-flash-lite` sebagai model utama dan `gemini-3.1-flash-lite` sebagai cadangan kalau model utama gagal. Keduanya cepat dan cukup untuk FAQ pendek seperti ini. Nama model bisa diganti lewat `.env`.

## Format response

Endpoint `/ask` menerima `{"query": "..."}` dan selalu mengembalikan bentuk yang sama, termasuk saat error. Contoh untuk cek tiket:

```json
{
  "status": "success",
  "intent": "ticket_status",
  "data": "Tiket TICKET-0005 (Reset password VPN gagal terus, kategori Access) saat ini berstatus \"Diproses\". Update terakhir: 27 Agustus 2026.",
  "meta": {
    "router": "llm",
    "ticket_id": "TICKET-0005",
    "ticket": {
      "ticket_id": "TICKET-0005",
      "category": "Access",
      "subject": "Reset password VPN gagal terus",
      "status": "Diproses",
      "last_update": "2026-08-27"
    }
  }
}
```

`status` isinya `success`, `not_found` (tiket tidak ada), atau `error`. `intent` isinya `faq`, `ticket_status`, atau `unknown`. `data` adalah jawaban untuk user. `meta` berisi info tambahan untuk pengecekan, yaitu metode router yang dipakai, lalu FAQ hasil retrieval beserta skornya atau data tiketnya.

Error yang ditangani:

- Body tidak valid atau query kosong dibalas 422.
- Kalau LLM gagal saat deteksi intent, router pindah ke keyword.
- Kalau model utama error, ada retry, lalu pindah ke model cadangan.
- Kalau embedding atau LLM tetap gagal, dibalas 503 dengan pesan bahwa layanan AI sedang tidak bisa merespons.
- Intent `unknown` dibalas pesan bahwa pertanyaan di luar cakupan.
- Kalau user minta cek tiket tapi tidak menyebut ID, sistem meminta ID-nya dan tidak menebak.
- ID tiket yang tidak ada di data dibalas `not_found`, aplikasi tidak crash.
- Kalau index gagal dibuat saat start, server tetap jalan dan index dicoba dibuat lagi saat ada pertanyaan FAQ.
- Error lain yang tidak terduga dicatat di log dan dibalas 500.

Ada juga `GET /health` untuk cek server, dan Swagger UI di `http://localhost:8000/docs`.

## Cara menjalankan

Salin `.env.example` jadi `.env`, lalu isi `GEMINI_API_KEY` dengan API key sendiri dari Google AI Studio. File `.env` sudah masuk `.gitignore` dan `.dockerignore`, jadi tidak ikut ke repo maupun ke image Docker. Variabel lain di `.env.example` sifatnya opsional (nama model, timeout, dan mode router).

```powershell
Copy-Item .env.example .env
```

### Tanpa Docker

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Kalau berhasil, di log akan muncul `Index FAISS siap: 31 FAQ, dimensi 3072`.

### Dengan Docker

```bash
docker build -t it-helpdesk-assistant .
docker run --rm -p 8000:8000 --env-file .env it-helpdesk-assistant
```

API key masuk ke container lewat `--env-file` saat dijalankan, jadi tidak ada di kode maupun di image. Uvicorn di dalam container listen di `0.0.0.0:8000` supaya bisa diakses dari luar container lewat port 8000.

### Mencoba endpoint

```bash
curl -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"query": "Apa status tiket TICKET-0042 saya?"}'
```

Di PowerShell:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/ask -ContentType "application/json" -Body '{"query": "Apa status tiket TICKET-0042 saya?"}'
```

Catatan untuk Windows: dari Python atau PowerShell lebih baik pakai `127.0.0.1` daripada `localhost`. Saya sempat bingung kenapa request lokal terasa lambat, ternyata `localhost` dicoba lewat IPv6 dulu dan baru pindah ke IPv4 setelah sekitar 2 detik.

### Menjalankan pengujian

```powershell
python scripts/run_scenarios.py
python scripts/run_scenarios.py --label "Docker" --out documentation/test_results_docker.md
pip install -r requirements-dev.txt
pytest -q
```

`run_scenarios.py` mengirim 10 pertanyaan uji ke `/ask` yang sedang jalan (lokal atau Docker) dan menyimpan hasilnya ke folder `documentation`. `pytest` menjalankan unit test yang tidak memanggil API Gemini.

## Hasil pengujian

Pengujian dilakukan dengan mengirim request sungguhan ke `/ask`, sekali ke server lokal dan sekali ke container Docker. Hasilnya sama, semua 10 skenario diarahkan ke komponen yang benar. Sebagai perbandingan, kalau hanya memakai router keyword, yang benar 8 dari 10. Jawaban lengkap dan response JSON tiap skenario ada di `documentation/test_results.md` (lokal) dan `documentation/test_results_docker.md` (Docker).

Untuk Docker, image berhasil di-build dari `python:3.11-slim`. Isinya hanya folder `app`, `data`, dan file `requirements.txt`, tanpa `.env`, dan container berjalan sebagai user non-root. Setelah container dijalankan dengan `--env-file .env`, endpoint `/health` dan `/ask` bisa diakses dari luar container.

### Lima skenario wajib

1. RAG, pertanyaan kebijakan: "Berapa jatah cuti tahunan untuk karyawan tetap?"
   Masuk ke `faq`. Jawabannya "Karyawan tetap mendapat jatah 12 hari cuti tahunan yang dapat diambil setelah masa kerja minimal 3 bulan." dengan sumber FAQ #1. FAQ #1 ada di urutan pertama hasil retrieval dengan skor 0.83. Sesuai.

2. RAG, bahasa santai: "Gimana caranya reset password VPN kantor? Akunku kayaknya kekunci"
   Masuk ke `faq`. Jawabannya "Reset password VPN dapat dilakukan mandiri melalui portal self-service IT, atau menghubungi tim IT Support jika akun terkunci." dengan sumber FAQ #8 (skor 0.82). Sesuai, walaupun kalimat pertanyaannya beda jauh dengan teks FAQ.

3. Tool, tiket ada: "Tolong cek status tiket TICKET-0005 saya"
   Masuk ke `ticket_status`. Jawabannya tiket TICKET-0005 (Reset password VPN gagal terus) berstatus "Diproses", update terakhir 27 Agustus 2026. Sesuai dengan data.

4. Tool, tiket tidak ada: "Apa status tiket TICKET-0042 saya?"
   Masuk ke `ticket_status` dengan status `not_found`. Jawabannya tiket TICKET-0042 tidak ditemukan, lalu user diminta mengecek lagi ID-nya atau menghubungi IT Support. Aplikasi tidak crash. Sesuai.

5. Di luar cakupan: "Rekomendasi tempat makan siang yang enak di dekat kantor dong"
   Masuk ke `unknown`. Sistem menjawab bahwa ia hanya bisa membantu pertanyaan kebijakan HR dan IT atau cek status tiket. Sesuai, dan pertanyaan ini tidak diteruskan ke RAG.

### Skenario tambahan

6. "Duit transport waktu dinas bisa diganti nggak? Gimana ngurusnya?" masuk ke `faq`, dan retrieval menemukan FAQ reimbursement (#23) di urutan pertama. Tapi LLM menjawab bahwa informasinya belum tersedia. Penjelasannya ada di bagian observasi. Router keyword salah di skenario ini karena menganggapnya `unknown`.
7. "Tiket saya kok belum ada kabar ya?" masuk ke `ticket_status`, tapi karena tidak ada ID, sistem meminta user menyebutkan ID tiketnya.
8. "Laptopku overheat, tiket nomor 10 udah diapain aja?" masuk ke `ticket_status`. Kata "tiket nomor 10" dibaca sebagai TICKET-0010, dan statusnya "Diproses".
9. "Berapa besar bonus akhir tahun untuk karyawan?" masuk ke `faq`. Karena tidak ada di knowledge base, sistem menjawab informasinya belum tersedia dan tidak mengarang angka. Router keyword juga salah di sini.
10. "Bagaimana cara membuat tiket kalau laptop saya rusak?" mengandung kata "tiket" tapi tetap masuk ke `faq`, lalu dijawab dengan prosedur dari FAQ #15 (lapor lewat tiket IT dengan kategori Hardware Issue).

### Uji error handling

Saya juga mencoba beberapa kondisi gagal dengan sengaja:

- Dengan API key yang salah, pertanyaan soal cuti dibalas 503 dengan pesan bahwa layanan AI tidak bisa merespons. Cek tiket TICKET-0005 tetap berhasil karena router pindah ke keyword dan tool-nya tidak butuh LLM.
- Dengan model utama diganti ke `gemini-2.5-flash` yang sudah dihentikan, pertanyaan tetap terjawab benar karena sistem pindah ke model cadangan.
- Query yang isinya spasi saja, dan body dengan nama field yang salah, sama-sama dibalas 422.
- Ada satu kejadian yang tidak disengaja. Waktu pengujian dijalankan berkali-kali, model utama sempat kena rate limit (429). Kesepuluh skenario tetap terjawab lewat model cadangan, hanya jadi lebih lambat.

Unit test offline (`pytest -q`) berjumlah 29 dan semuanya lolos.

### Observasi

Router LLM lebih bisa diandalkan daripada keyword. Keyword gagal di skenario 6 dan 9 karena tidak ada kata kunci yang cocok ("duit transport", "bonus"), padahal keduanya pertanyaan HR. Di skenario 10 keyword kebetulan benar, tapi aturannya gampang salah. Kalimat seperti "cek cara bikin tiket" akan dianggap cek status karena ada kata "cek".

Retrieval-nya akurat. Untuk pertanyaan yang jawabannya ada di knowledge base, FAQ yang benar selalu ada di urutan pertama dengan skor sekitar 0.81 sampai 0.83. Pertanyaan yang bahasanya jauh dari teks FAQ (skenario 6) tetap menemukan FAQ yang benar, hanya skornya lebih rendah (0.70).

Skenario 6 menurut saya paling menarik. Retrieval sudah benar, tapi LLM memilih tidak menjawab karena knowledge base hanya menyebut "reimbursement biaya kerja" dan tidak bilang transport dinas termasuk di dalamnya. Saya sudah menambahkan aturan di prompt supaya LLM tetap menjawab bagian yang ada kalau context hanya menjawab sebagian, tapi hasilnya tetap sama. Ini aman karena LLM tidak mengarang kebijakan, tapi kurang membantu user. Perbaikannya lebih tepat di sisi data, misalnya FAQ reimbursement ditulis lebih jelas.

Skor similarity juga tidak bisa dipakai sebagai batas untuk menolak pertanyaan. Pertanyaan soal bonus (yang memang tidak ada jawabannya) punya skor 0.68, hampir sama dengan skenario 6 (0.70) yang dokumennya relevan. Jadi keputusan menolak tetap diserahkan ke aturan di prompt.

Untuk kecepatan, dalam kondisi normal cek tiket butuh sekitar 0.3 sampai 0.4 detik dan pertanyaan FAQ sekitar 1.1 sampai 1.2 detik, baik lokal maupun di Docker. Cek tiket sebenarnya bisa lebih cepat kalau ID tiket langsung dideteksi pakai regex tanpa LLM, tapi tidak saya lakukan supaya pertanyaan yang isinya campuran tetap dinilai oleh LLM.

## Keterbatasan

- Belum ada login. Siapa pun yang tahu ID tiket bisa melihat statusnya, dan sistem tidak bisa menjawab "tiket saya" tanpa ID.
- Satu pertanyaan hanya diproses untuk satu intent, dan tidak ada memori percakapan. Kalau user menanyakan dua hal sekaligus, hanya satu yang dijawab.
- LLM cukup ketat, jadi kadang menjawab "belum tersedia" padahal sebagian informasinya ada (skenario 6). Kualitas jawaban sangat tergantung kelengkapan knowledge base.
- Hasil LLM tidak selalu sama persis antar run. Pertanyaan yang ada di perbatasan dua intent bisa saja diklasifikasikan berbeda, dan jumlah skenario uji juga masih sedikit.
- Kalau API Gemini mati total, router turun ke keyword yang lebih kaku, dan pertanyaan FAQ tetap tidak bisa dijawab karena embedding juga butuh API.
- Sangat bergantung pada ketersediaan dan kuota Gemini. Satu pertanyaan FAQ butuh dua panggilan LLM dan satu embedding, jadi kuota free tier cepat habis. Model utama yang sedang mati juga tetap dicoba dulu di setiap request.
- Index FAISS hanya disimpan di memori dan dibuat ulang setiap start. Untuk 31 FAQ tidak masalah, tapi untuk data besar sebaiknya disimpan ke file. Data tiket juga dimuat sekali, jadi kalau CSV-nya berubah server harus di-restart.
- ID tiket hanya dikenali kalau formatnya "TICKET" atau "tiket" diikuti angka.

## Struktur project

```
app/
  main.py        endpoint /ask dan /health, validasi, error handling
  router.py      deteksi intent, ambil ticket_id, routing
  rag.py         embedding, FAISS, semantic search, jawaban LLM
  tools.py       cek status tiket
  llm.py         konfigurasi dan client Gemini (timeout, retry, model cadangan)
data/
  it_helpdesk_knowledge_base.csv
  mock_tickets.csv
documentation/
  test_results.md          hasil uji lokal
  test_results_docker.md   hasil uji di Docker
scripts/
  run_scenarios.py         menjalankan 10 skenario uji ke /ask
tests/
  test_offline.py          unit test tanpa API
Dockerfile
.dockerignore
.env.example
requirements.txt
requirements-dev.txt
pytest.ini
```
