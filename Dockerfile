FROM python:3.11-slim

WORKDIR /app

COPY pyproject.toml requirements.txt requirements.lock /app/
RUN pip install --no-cache-dir -e .[dev]

COPY . /app/

EXPOSE 5000 8000

CMD ["python", "-m", "src.run_dashboard"]
