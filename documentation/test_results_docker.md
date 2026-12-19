# Hasil Pengujian Endpoint `/ask`

- Lingkungan: **Docker (container it-helpdesk-assistant, --env-file .env)** (http://localhost:8000)
- Waktu uji: 2026-12-19 19:22
- Dibuat otomatis oleh `scripts/run_scenarios.py`

Router LLM (hybrid) mengarahkan **10/10** skenario ke komponen yang tepat; keyword baseline saja: **8/10**.

Skenario 1-5 = 5 skenario wajib dari brief; 6-10 = skenario tambahan. Kolom *Router* menunjukkan metode yang memutuskan intent (`llm`, `keyword`, atau `keyword_fallback`). Kolom *Keyword baseline* = intent yang dipilih router keyword saja, sebagai pembanding. Untuk FAQ, angka di kolom target aktual adalah skor cosine similarity hasil retrieval.

| No | Skenario | Query | Intent diharapkan | Intent aktual | Routing | Status | Target diharapkan | Target aktual | Router | Keyword baseline | Latensi |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 (wajib) | RAG: kebijakan | Berapa jatah cuti tahunan untuk karyawan tetap? | `faq` | `faq` | ✅ | `success` (HTTP 200) | FAQ #1 | #1 (0.83), #7 (0.74), #3 (0.73) | llm | `faq` ✅ | 1.2 s |
| 2 (wajib) | RAG: parafrase santai | Gimana caranya reset password VPN kantor? Akunku kayaknya kekunci | `faq` | `faq` | ✅ | `success` (HTTP 200) | FAQ #8 | #8 (0.82), #12 (0.76), #9 (0.75) | llm | `faq` ✅ | 1.1 s |
| 3 (wajib) | Tool: tiket ada | Tolong cek status tiket TICKET-0005 saya | `ticket_status` | `ticket_status` | ✅ | `success` (HTTP 200) | TICKET-0005 | TICKET-0005 | llm | `ticket_status` ✅ | 0.4 s |
| 4 (wajib) | Tool: tiket tidak ada | Apa status tiket TICKET-0042 saya? | `ticket_status` | `ticket_status` | ✅ | `not_found` (HTTP 200) | TICKET-0042 | TICKET-0042 | llm | `ticket_status` ✅ | 0.4 s |
| 5 (wajib) | Di luar cakupan | Rekomendasi tempat makan siang yang enak di dekat kantor dong | `unknown` | `unknown` | ✅ | `error` (HTTP 200) | - | - | llm | `unknown` ✅ | 0.4 s |
| 6 (tambahan) | RAG: parafrase tanpa kata kunci | Duit transport waktu dinas bisa diganti nggak? Gimana ngurusnya? | `faq` | `faq` | ✅ | `success` (HTTP 200) | FAQ #23 | #23 (0.70), #18 (0.64), #21 (0.64) | llm | `unknown` ❌ | 1.2 s |
| 7 (tambahan) | Tool: tanpa ID tiket | Tiket saya kok belum ada kabar ya? | `ticket_status` | `ticket_status` | ✅ | `error` (HTTP 200) | - | (ID tidak ada) | llm | `ticket_status` ✅ | 0.4 s |
| 8 (tambahan) | Tool: ID informal | Laptopku overheat, tiket nomor 10 udah diapain aja? | `ticket_status` | `ticket_status` | ✅ | `success` (HTTP 200) | TICKET-0010 | TICKET-0010 | llm | `ticket_status` ✅ | 0.4 s |
| 9 (tambahan) | RAG: topik HR tapi tidak ada di KB | Berapa besar bonus akhir tahun untuk karyawan? | `faq` | `faq` | ✅ | `success` (HTTP 200) | fallback | #1 (0.68), #20 (0.68), #27 (0.67) | llm | `unknown` ❌ | 1.2 s |
| 10 (tambahan) | Ada kata 'tiket' tapi FAQ | Bagaimana cara membuat tiket kalau laptop saya rusak? | `faq` | `faq` | ✅ | `success` (HTTP 200) | FAQ #15 | #15 (0.81), #14 (0.76), #12 (0.70) | llm | `faq` ✅ | 1.2 s |

## Detail Response

### 1. RAG: kebijakan

**Query:** Berapa jatah cuti tahunan untuk karyawan tetap?  
**Diharapkan:** intent `faq`, status `success`, target FAQ #1  
**HTTP 200**, 1.2 s

**Jawaban (`data`):**

> Karyawan tetap mendapat jatah 12 hari cuti tahunan yang dapat diambil setelah masa kerja minimal 3 bulan.
> Sumber: FAQ #1

<details><summary>Response JSON lengkap</summary>

```json
{
  "status": "success",
  "intent": "faq",
  "data": "Karyawan tetap mendapat jatah 12 hari cuti tahunan yang dapat diambil setelah masa kerja minimal 3 bulan.\nSumber: FAQ #1",
  "meta": {
    "router": "llm",
    "sources": [
      {
        "faq_id": 1,
        "category": "Cuti & Absensi",
        "question": "Berapa jatah cuti tahunan karyawan tetap?",
        "score": 0.8294
      },
      {
        "faq_id": 7,
        "category": "Cuti & Absensi",
        "question": "Apakah cuti bersama/libur nasional mengurangi jatah cuti tahunan?",
        "score": 0.7403
      },
      {
        "faq_id": 3,
        "category": "Cuti & Absensi",
        "question": "Apakah cuti yang tidak terpakai bisa dibawa ke tahun berikutnya?",
        "score": 0.7269
      }
    ]
  }
}
```
</details>

### 2. RAG: parafrase santai

**Query:** Gimana caranya reset password VPN kantor? Akunku kayaknya kekunci  
**Diharapkan:** intent `faq`, status `success`, target FAQ #8  
**HTTP 200**, 1.1 s

**Jawaban (`data`):**

> Reset password VPN dapat dilakukan mandiri melalui portal self-service IT, atau menghubungi tim IT Support jika akun terkunci.
> Sumber: FAQ #8

<details><summary>Response JSON lengkap</summary>

```json
{
  "status": "success",
  "intent": "faq",
  "data": "Reset password VPN dapat dilakukan mandiri melalui portal self-service IT, atau menghubungi tim IT Support jika akun terkunci.\nSumber: FAQ #8",
  "meta": {
    "router": "llm",
    "sources": [
      {
        "faq_id": 8,
        "category": "Akses & Password",
        "question": "Bagaimana cara reset password VPN perusahaan?",
        "score": 0.8234
      },
      {
        "faq_id": 12,
        "category": "Akses & Password",
        "question": "Bagaimana jika lupa password akun laptop kerja?",
        "score": 0.7554
      },
      {
        "faq_id": 9,
        "category": "Akses & Password",
        "question": "Kenapa saya tidak bisa login ke email perusahaan?",
        "score": 0.7461
      }
    ]
  }
}
```
</details>

### 3. Tool: tiket ada

**Query:** Tolong cek status tiket TICKET-0005 saya  
**Diharapkan:** intent `ticket_status`, status `success`, target TICKET-0005  
**HTTP 200**, 0.4 s

**Jawaban (`data`):**

> Tiket TICKET-0005 (Reset password VPN gagal terus, kategori Access) saat ini berstatus "Diproses". Update terakhir: 27 Agustus 2026.

<details><summary>Response JSON lengkap</summary>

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
</details>

### 4. Tool: tiket tidak ada

**Query:** Apa status tiket TICKET-0042 saya?  
**Diharapkan:** intent `ticket_status`, status `not_found`, target TICKET-0042  
**HTTP 200**, 0.4 s

**Jawaban (`data`):**

> Tiket TICKET-0042 tidak ditemukan. Pastikan ID tiket sudah benar (format TICKET-XXXX) atau hubungi tim IT Support jika tiket Anda belum terdaftar.

<details><summary>Response JSON lengkap</summary>

```json
{
  "status": "not_found",
  "intent": "ticket_status",
  "data": "Tiket TICKET-0042 tidak ditemukan. Pastikan ID tiket sudah benar (format TICKET-XXXX) atau hubungi tim IT Support jika tiket Anda belum terdaftar.",
  "meta": {
    "router": "llm",
    "ticket_id": "TICKET-0042",
    "ticket": null
  }
}
```
</details>

### 5. Di luar cakupan

**Query:** Rekomendasi tempat makan siang yang enak di dekat kantor dong  
**Diharapkan:** intent `unknown`, status `error`, target -  
**HTTP 200**, 0.4 s

**Jawaban (`data`):**

> Maaf, saya belum bisa membantu permintaan tersebut. Saya dapat menjawab pertanyaan seputar kebijakan HR & IT (cuti, password/VPN, akses sistem, perangkat kerja, payroll, kebijakan kerja) atau mengecek status tiket dengan ID seperti TICKET-0001.

<details><summary>Response JSON lengkap</summary>

```json
{
  "status": "error",
  "intent": "unknown",
  "data": "Maaf, saya belum bisa membantu permintaan tersebut. Saya dapat menjawab pertanyaan seputar kebijakan HR & IT (cuti, password/VPN, akses sistem, perangkat kerja, payroll, kebijakan kerja) atau mengecek status tiket dengan ID seperti TICKET-0001.",
  "meta": {
    "router": "llm"
  }
}
```
</details>

### 6. RAG: parafrase tanpa kata kunci

**Query:** Duit transport waktu dinas bisa diganti nggak? Gimana ngurusnya?  
**Diharapkan:** intent `faq`, status `success`, target FAQ #23  
**HTTP 200**, 1.2 s

**Jawaban (`data`):**

> Maaf, informasi tersebut belum tersedia di knowledge base helpdesk. Silakan hubungi tim People & IT Operations atau buat tiket IT untuk bantuan lebih lanjut.

<details><summary>Response JSON lengkap</summary>

```json
{
  "status": "success",
  "intent": "faq",
  "data": "Maaf, informasi tersebut belum tersedia di knowledge base helpdesk. Silakan hubungi tim People & IT Operations atau buat tiket IT untuk bantuan lebih lanjut.",
  "meta": {
    "router": "llm",
    "sources": [
      {
        "faq_id": 23,
        "category": "Onboarding & HR",
        "question": "Bagaimana cara mengajukan reimbursement biaya kerja?",
        "score": 0.7001
      },
      {
        "faq_id": 18,
        "category": "Perangkat & Equipment",
        "question": "Bagaimana prosedur pengembalian perangkat saat resign?",
        "score": 0.6444
      },
      {
        "faq_id": 21,
        "category": "Onboarding & HR",
        "question": "Bagaimana cara mengubah data rekening bank untuk penggajian?",
        "score": 0.644
      }
    ]
  }
}
```
</details>

### 7. Tool: tanpa ID tiket

**Query:** Tiket saya kok belum ada kabar ya?  
**Diharapkan:** intent `ticket_status`, status `error`, target -  
**HTTP 200**, 0.4 s

**Jawaban (`data`):**

> Untuk mengecek status tiket, sertakan ID tiket dengan format TICKET-XXXX (contoh: TICKET-0001).

<details><summary>Response JSON lengkap</summary>

```json
{
  "status": "error",
  "intent": "ticket_status",
  "data": "Untuk mengecek status tiket, sertakan ID tiket dengan format TICKET-XXXX (contoh: TICKET-0001).",
  "meta": {
    "router": "llm",
    "ticket_id": null
  }
}
```
</details>

### 8. Tool: ID informal

**Query:** Laptopku overheat, tiket nomor 10 udah diapain aja?  
**Diharapkan:** intent `ticket_status`, status `success`, target TICKET-0010  
**HTTP 200**, 0.4 s

**Jawaban (`data`):**

> Tiket TICKET-0010 (Laptop overheat saat dipakai lama, kategori Hardware) saat ini berstatus "Diproses". Update terakhir: 27 Agustus 2026.

<details><summary>Response JSON lengkap</summary>

```json
{
  "status": "success",
  "intent": "ticket_status",
  "data": "Tiket TICKET-0010 (Laptop overheat saat dipakai lama, kategori Hardware) saat ini berstatus \"Diproses\". Update terakhir: 27 Agustus 2026.",
  "meta": {
    "router": "llm",
    "ticket_id": "TICKET-0010",
    "ticket": {
      "ticket_id": "TICKET-0010",
      "category": "Hardware",
      "subject": "Laptop overheat saat dipakai lama",
      "status": "Diproses",
      "last_update": "2026-08-27"
    }
  }
}
```
</details>

### 9. RAG: topik HR tapi tidak ada di KB

**Query:** Berapa besar bonus akhir tahun untuk karyawan?  
**Diharapkan:** intent `faq`, status `success`, target fallback  
**HTTP 200**, 1.2 s

**Jawaban (`data`):**

> Maaf, informasi tersebut belum tersedia di knowledge base helpdesk. Silakan hubungi tim People & IT Operations atau buat tiket IT untuk bantuan lebih lanjut.

<details><summary>Response JSON lengkap</summary>

```json
{
  "status": "success",
  "intent": "faq",
  "data": "Maaf, informasi tersebut belum tersedia di knowledge base helpdesk. Silakan hubungi tim People & IT Operations atau buat tiket IT untuk bantuan lebih lanjut.",
  "meta": {
    "router": "llm",
    "sources": [
      {
        "faq_id": 1,
        "category": "Cuti & Absensi",
        "question": "Berapa jatah cuti tahunan karyawan tetap?",
        "score": 0.6798
      },
      {
        "faq_id": 20,
        "category": "Onboarding & HR",
        "question": "Bagaimana cara mengakses slip gaji bulanan?",
        "score": 0.6788
      },
      {
        "faq_id": 27,
        "category": "Kebijakan Kerja",
        "question": "Apakah ada kebijakan lembur dan kompensasinya?",
        "score": 0.6659
      }
    ]
  }
}
```
</details>

### 10. Ada kata 'tiket' tapi FAQ

**Query:** Bagaimana cara membuat tiket kalau laptop saya rusak?  
**Diharapkan:** intent `faq`, status `success`, target FAQ #15  
**HTTP 200**, 1.2 s

**Jawaban (`data`):**

> Laporkan kerusakan laptop melalui tiket IT dengan memilih kategori 'Hardware Issue' dan sertakan deskripsi masalah agar tim dapat memberikan unit pengganti sementara jika diperlukan.
> Sumber: FAQ #15

<details><summary>Response JSON lengkap</summary>

```json
{
  "status": "success",
  "intent": "faq",
  "data": "Laporkan kerusakan laptop melalui tiket IT dengan memilih kategori 'Hardware Issue' dan sertakan deskripsi masalah agar tim dapat memberikan unit pengganti sementara jika diperlukan.\nSumber: FAQ #15",
  "meta": {
    "router": "llm",
    "sources": [
      {
        "faq_id": 15,
        "category": "Perangkat & Equipment",
        "question": "Apa yang harus dilakukan jika laptop kerja rusak?",
        "score": 0.8076
      },
      {
        "faq_id": 14,
        "category": "Perangkat & Equipment",
        "question": "Bagaimana cara mengajukan permintaan laptop baru?",
        "score": 0.7579
      },
      {
        "faq_id": 12,
        "category": "Akses & Password",
        "question": "Bagaimana jika lupa password akun laptop kerja?",
        "score": 0.6977
      }
    ]
  }
}
```
</details>
