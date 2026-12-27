FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY data ./data
COPY services ./services
COPY scripts ./scripts

ENV TWIGGY_DATABASE_URL=sqlite:////app/twiggy.db
RUN python -m services.commerce.app.seed

EXPOSE 8000
CMD ["uvicorn", "services.commerce.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
