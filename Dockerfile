FROM python:3.14-slim
WORKDIR /app
COPY server.py index.html style.css app.js ./
RUN mkdir /data && chown 1000:1000 /data
ENV DATA_DIR=/data \
    PYTHONUNBUFFERED=1
USER 1000:1000
EXPOSE 5173
CMD ["python", "server.py"]
