FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY oot_core.py oot_storage.py oot_db.py oot_report.py oot_web.py manage.py manifest.py MANIFEST.sha256 ./
COPY static static
RUN useradd -r -u 10001 oot && mkdir /data && chown oot /data
USER oot
ENV OOT_DATA=/data
EXPOSE 8000
CMD ["waitress-serve", "--listen=0.0.0.0:8000", "--threads=8", "--call", "oot_web:create_default_app"]
