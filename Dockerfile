FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY servidor/ servidor/
COPY cliente/ cliente/

ENV STOP_HOST=0.0.0.0
ENV STOP_PORTA=8080

EXPOSE 8080

CMD ["python", "-m", "servidor.main"]