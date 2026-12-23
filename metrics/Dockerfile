FROM python:3.12-slim

WORKDIR /repo
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

CMD ["python", "metrics/coupling.py", "--help"]
