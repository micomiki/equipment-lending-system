
FROM python:3.13-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Only Equipment Service code and RabbitMQ publisher
COPY services/__init__.py ./services/__init__.py
COPY services/equipment_service/ ./services/equipment_service/
COPY messaging/__init__.py ./messaging/__init__.py
COPY messaging/publisher.py ./messaging/publisher.py

EXPOSE 8001

CMD ["uvicorn", "services.equipment_service.main:app", "--host", "0.0.0.0", "--port", "8001"]
