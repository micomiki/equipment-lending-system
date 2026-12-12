
FROM python:3.13-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Only Loan Service code and required communication modules
COPY services/__init__.py ./services/__init__.py
COPY services/loan_service/ ./services/loan_service/
COPY clients/__init__.py ./clients/__init__.py
COPY clients/equipment_client.py ./clients/equipment_client.py
COPY messaging/__init__.py ./messaging/__init__.py
COPY messaging/consumer.py ./messaging/consumer.py

EXPOSE 8002

CMD ["uvicorn", "services.loan_service.main:app", "--host", "0.0.0.0", "--port", "8002"]
