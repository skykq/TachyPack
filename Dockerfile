FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src ./src
RUN pip install --no-cache-dir .

ENV PYTHONUNBUFFERED=1
EXPOSE 8787

# Gateway only. The desktop agent stays on the Windows or Mac machine.
CMD ["tachypack", "gateway"]
