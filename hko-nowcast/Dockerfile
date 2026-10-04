# Pin the linux/amd64 child manifest directly, so builds never depend on
# multi-arch index resolution. (This machine once had corrupted cached blobs
# that made runs fail with "exec format error"; pinning + a clean pull avoids
# that class of problem.)
FROM python:3.12-slim@sha256:44ff437bba879d4941b710a369a8f19266aea34b29002807f0c487fabc9eec9b

WORKDIR /app

RUN pip install --no-cache-dir requests pandas pyarrow

# Set by compose as well; kept here so a plain `docker run` still writes
# into the mounted volume instead of the image filesystem.
ENV HKO_NOWCAST_OUTPUT_DIR=/data \
    HKO_NOWCAST_IN_DOCKER=1 \
    PYTHONUNBUFFERED=1

# The script is bind-mounted by docker-compose so edits apply without a rebuild.
ENTRYPOINT ["python", "-u", "/app/HKO_nowcast_forecasts.py"]
