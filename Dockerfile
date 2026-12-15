FROM python:3.12-slim
WORKDIR /app
COPY streamdrive.py ./
ENV HOST=0.0.0.0 PORT=8000 STREAMDRIVE_DB=/data/library.db
VOLUME /data
EXPOSE 8000
CMD ["python", "streamdrive.py"]
