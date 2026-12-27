FROM python:3.12-alpine
LABEL org.opencontainers.image.title="jellyfin-betaseries-sync" \
      org.opencontainers.image.description="Mark episodes and movies as watched on BetaSeries when watched in Jellyfin" \
      org.opencontainers.image.source="https://github.com/CHANGEME/jellyfin-betaseries-sync" \
      org.opencontainers.image.licenses="MIT"
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data PORT=5090
RUN addgroup -g 1000 app && adduser -D -u 1000 -G app app && mkdir -p /data && chown app:app /data
COPY app/app.py /app/app.py
USER app
VOLUME ["/data"]
EXPOSE 5090
HEALTHCHECK --interval=60s --timeout=5s CMD wget -qO- http://127.0.0.1:${PORT}/health >/dev/null || exit 1
CMD ["python", "/app/app.py"]
