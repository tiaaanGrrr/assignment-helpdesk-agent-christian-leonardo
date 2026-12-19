# Pola Sesi 14.2: FROM python -> WORKDIR -> COPY requirements -> RUN pip -> COPY kode -> CMD
FROM python:3.11-slim

# Jangan buffer stdout/stderr (log langsung muncul di `docker logs`) & jangan tulis .pyc.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_ROOT_USER_ACTION=ignore

WORKDIR /app

# Dependencies dulu, di layer terpisah: selama requirements.txt tidak berubah,
# layer ini diambil dari cache dan build ulang setelah edit kode jadi cepat.
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# Source code dan data. File .env TIDAK ikut masuk image (lihat .dockerignore);
# API key dikirim saat runtime lewat `docker run --env-file .env`.
COPY app/ ./app/
COPY data/ ./data/

# Jalankan sebagai user non-root.
RUN useradd --create-home appuser
USER appuser

EXPOSE 8000

# --host 0.0.0.0 wajib agar API bisa diakses dari luar container.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
