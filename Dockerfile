# One image, two roles. Default: UI with the API embedded, on $PORT (Hugging Face Docker Spaces use 7860).
# docker-compose.yml runs the same image as separate API and UI services.
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HOME=/app/.cache/huggingface DATA_DIR=/app/data
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

# Bake the retrieval models in, so the first visitor doesn't wait for a download.
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; \
SentenceTransformer('BAAI/bge-small-en-v1.5'); CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"

COPY . .
# After COPY, which would reset the owner of data/ to root.
RUN useradd -m app && mkdir -p data && chown -R app data .cache
USER app
EXPOSE 7860
CMD ["sh", "-c", "exec streamlit run ui/app.py --server.port ${PORT:-7860} --server.address 0.0.0.0 --server.headless true"]
