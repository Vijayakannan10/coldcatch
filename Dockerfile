FROM python:3.12-slim
WORKDIR /app

# CPU-only PyTorch (smaller, no graphics card needed on the server)
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt psycopg2-binary

COPY . .
ENV PORT=8000
WORKDIR /app/backend
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
