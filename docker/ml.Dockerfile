# ML-сервис: e5, CLIP, EasyOCR, faster-whisper. Без видеокарты работает на процессоре, медленнее.
FROM python:3.12-slim
RUN pip install --no-cache-dir uv==0.9.18
RUN uv pip install --system --no-cache torch==2.6.0 torchvision==0.21.0 \
    --index-url https://download.pytorch.org/whl/cpu \
    && uv pip install --system --no-cache sentence-transformers==6.3.0 easyocr==1.7.2 \
    faster-whisper==1.2.1 fastapi uvicorn pillow
WORKDIR /srv
COPY ml/ ./ml/
ENV HF_HOME=/models/hf EASYOCR_MODULE_PATH=/models/easyocr
CMD ["uvicorn", "ml.service:app", "--host", "0.0.0.0", "--port", "8100"]
