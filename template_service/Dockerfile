# Build from the repository root:  docker build -f template_service/Dockerfile -t face-template-service .
# Run:  docker run -p 8099:8099 -e FACE_TEMPLATE_SERVICE_KEY=<long secret> face-template-service
FROM python:3.12-slim
WORKDIR /app
COPY template_service/requirements.txt template_service/requirements.txt
RUN pip install --no-cache-dir -r template_service/requirements.txt
COPY connector connector
COPY template_service template_service
COPY scripts scripts
RUN python scripts/download_models.py
ENV FACECONN_MODELS=/app/models
EXPOSE 8099
CMD ["python", "-m", "template_service.server", "--host", "0.0.0.0", "--port", "8099"]
