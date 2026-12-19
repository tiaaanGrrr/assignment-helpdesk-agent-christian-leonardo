"""
Menguji endpoint /ask end-to-end dengan skenario uji, lalu menulis hasilnya ke Markdown.

Server harus sudah berjalan (lokal dengan uvicorn atau di container Docker).
Jalankan dari root project:

    python scripts/run_scenarios.py
    python scripts/run_scenarios.py --base-url http://127.0.0.1:8000 --label "Docker" --out documentation/test_results_docker.md

Skenario 1-5 adalah 5 skenario wajib dari brief, 6-10 skenario tambahan.
Kolom "Keyword baseline" menunjukkan intent yang akan dipilih router keyword saja (tanpa LLM),
sebagai pembanding.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

try:
    from app.router import keyword_intent
except Exception:  # dependency app tidak terpasang: kolom pembanding dilewati
    keyword_intent = None

SCENARIOS = [
    # (kategori, query, intent yang diharapkan, status yang diharapkan, sumber/tiket yang diharapkan)
    ("RAG: kebijakan", "Berapa jatah cuti tahunan untuk karyawan tetap?", "faq", "success", "FAQ #1"),
    ("RAG: parafrase santai", "Gimana caranya reset password VPN kantor? Akunku kayaknya kekunci", "faq", "success", "FAQ #8"),
    ("Tool: tiket ada", "Tolong cek status tiket TICKET-0005 saya", "ticket_status", "success", "TICKET-0005"),
    ("Tool: tiket tidak ada", "Apa status tiket TICKET-0042 saya?", "ticket_status", "not_found", "TICKET-0042"),
    ("Di luar cakupan", "Rekomendasi tempat makan siang yang enak di dekat kantor dong", "unknown", "error", "-"),
    ("RAG: parafrase tanpa kata kunci", "Duit transport waktu dinas bisa diganti nggak? Gimana ngurusnya?", "faq", "success", "FAQ #23"),
    ("Tool: tanpa ID tiket", "Tiket saya kok belum ada kabar ya?", "ticket_status", "error", "-"),
    ("Tool: ID informal", "Laptopku overheat, tiket nomor 10 udah diapain aja?", "ticket_status", "success", "TICKET-0010"),
    ("RAG: topik HR tapi tidak ada di KB", "Berapa besar bonus akhir tahun untuk karyawan?", "faq", "success", "fallback"),
    ("Ada kata 'tiket' tapi FAQ", "Bagaimana cara membuat tiket kalau laptop saya rusak?", "faq", "success", "FAQ #15"),
]
REQUIRED = 5


def post_ask(base_url: str, query: str, timeout: float) -> tuple[int, dict, float]:
    payload = json.dumps({"query": query}).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url}/ask", data=payload, headers={"Content-Type": "application/json"}, method="POST"
    )
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            code, body = response.status, json.loads(response.read())
    except urllib.error.HTTPError as e:  # 4xx/5xx tetap punya body JSON
        code, body = e.code, json.loads(e.read() or b"{}")
    return code, body, time.perf_counter() - start


def actual_target(body: dict) -> str:
    meta = body.get("meta") or {}
    if body.get("intent") == "faq":
        return ", ".join(f"#{s['faq_id']} ({s['score']:.2f})" for s in meta.get("sources", []))
    if body.get("intent") == "ticket_status":
        return meta.get("ticket_id") or "(ID tidak ada)"
    return "-"


def cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", "<br>")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--out", default=str(ROOT / "documentation" / "test_results.md"))
    parser.add_argument("--label", default="Lokal (uvicorn)")
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()

    rows, details, routed_ok = [], [], 0
    for no, (category, query, exp_intent, exp_status, exp_target) in enumerate(SCENARIOS, start=1):
        code, body, seconds = post_ask(args.base_url, query, args.timeout)
        ok = body.get("intent") == exp_intent
        routed_ok += ok
        kw = keyword_intent(query) if keyword_intent else "-"
        tag = "wajib" if no <= REQUIRED else "tambahan"
        print(f"[{no:2}] {'OK ' if ok else 'MISS'} intent={body.get('intent')} status={body.get('status')} "
              f"http={code} {seconds:.1f}s | {query}")
        rows.append(
            f"| {no} ({tag}) | {cell(category)} | {cell(query)} | `{exp_intent}` | `{body.get('intent')}` "
            f"| {'✅' if ok else '❌'} | `{body.get('status')}` (HTTP {code}) | {cell(exp_target)} "
            f"| {cell(actual_target(body))} | {(body.get('meta') or {}).get('router', '-')} "
            f"| `{kw}` {'✅' if kw == exp_intent else '❌'} | {seconds:.1f} s |"
        )
        details.append(
            f"### {no}. {category}\n\n"
            f"**Query:** {query}  \n"
            f"**Diharapkan:** intent `{exp_intent}`, status `{exp_status}`, target {exp_target}  \n"
            f"**HTTP {code}**, {seconds:.1f} s\n\n"
            f"**Jawaban (`data`):**\n\n> " + str(body.get("data", "")).replace("\n", "\n> ") + "\n\n"
            "<details><summary>Response JSON lengkap</summary>\n\n```json\n"
            + json.dumps(body, ensure_ascii=False, indent=2) + "\n```\n</details>\n"
        )

    kw_ok = sum(keyword_intent(q) == e for _, q, e, _, _ in SCENARIOS) if keyword_intent else None
    summary = f"Router LLM (hybrid) mengarahkan **{routed_ok}/{len(SCENARIOS)}** skenario ke komponen yang tepat"
    if kw_ok is not None:
        summary += f"; keyword baseline saja: **{kw_ok}/{len(SCENARIOS)}**"
    print("\n" + summary.replace("**", ""))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        f"# Hasil Pengujian Endpoint `/ask`\n\n"
        f"- Lingkungan: **{args.label}** ({args.base_url})\n"
        f"- Waktu uji: {datetime.now():%Y-%m-%d %H:%M}\n"
        f"- Dibuat otomatis oleh `scripts/run_scenarios.py`\n\n"
        f"{summary}.\n\n"
        "Skenario 1-5 = 5 skenario wajib dari brief; 6-10 = skenario tambahan. "
        "Kolom *Router* menunjukkan metode yang memutuskan intent (`llm`, `keyword`, atau `keyword_fallback`). "
        "Kolom *Keyword baseline* = intent yang dipilih router keyword saja, sebagai pembanding. "
        "Untuk FAQ, angka di kolom target aktual adalah skor cosine similarity hasil retrieval.\n\n"
        "| No | Skenario | Query | Intent diharapkan | Intent aktual | Routing | Status | Target diharapkan "
        "| Target aktual | Router | Keyword baseline | Latensi |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|\n"
        + "\n".join(rows) + "\n\n## Detail Response\n\n" + "\n".join(details),
        encoding="utf-8",
    )
    print(f"Hasil ditulis ke {out}")


if __name__ == "__main__":
    main()
