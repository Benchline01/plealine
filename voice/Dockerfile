FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 VOICE_MODEL_DIR=/srv/models
WORKDIR /srv/voice
COPY requirements.txt .
# CPU build of PyTorch; for an NVIDIA GPU use the CUDA wheels instead.
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt
COPY app ./app
EXPOSE 8100
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8100"]
