FROM python:3.12-slim
ENV TZ=Europe/Stockholm PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
VOLUME ["/app/data", "/app/reports", "/app/logs"]
EXPOSE 8050
CMD ["python", "main.py", "daemon", "--terminal", "--host", "0.0.0.0"]
