FROM python:3.9-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Hugging Face Spaces often use port 7860
ENV PORT=7860
ENV TMP_DIR=/data/uploads

# Ensure data dir exists
RUN mkdir -p /data/uploads && chmod 777 /data/uploads

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port $PORT"]
