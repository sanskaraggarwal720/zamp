FROM python:3.11-slim
WORKDIR /app
# OpenCV (used by RapidOCR) needs these shared libraries on slim images
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# generate demo PDFs and fetch OCR models at build time, not during the first live demo
RUN python -m corpus.generate && python -c "from rapidocr import RapidOCR; RapidOCR()"
ENV PORT=8000 AP_DB=/app/data/ap.db
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
