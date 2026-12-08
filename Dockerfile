FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r /app/requirements.txt

COPY run.py /app/run.py
COPY workbench /app/workbench
COPY static /app/static
COPY zero-kvm-direct-install /app/zero-kvm-direct-install

RUN mkdir -p /app/data/snapshots

EXPOSE 8765

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/config', timeout=3)" || exit 1

CMD ["python", "run.py", "--host", "0.0.0.0", "--port", "8765", "--data-dir", "/app/data"]
