FROM debian:bookworm-slim AS telegram-api-build
RUN apt-get update && apt-get install -y --no-install-recommends git cmake make g++ gperf libssl-dev zlib1g-dev ca-certificates && rm -rf /var/lib/apt/lists/*
RUN git clone --recursive https://github.com/tdlib/telegram-bot-api.git /src && cmake -S /src -B /build -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE="-O2 -DNDEBUG" && cmake --build /build --target telegram-bot-api --parallel 4
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/app/data
RUN sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources && apt-get update && apt-get install -y --no-install-recommends ca-certificates libssl3 zlib1g 7zip unrar && rm -rf /var/lib/apt/lists/*
COPY --from=telegram-api-build /build/telegram-bot-api /usr/local/bin/telegram-bot-api
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home --uid 10001 app && mkdir -p /app/data /tmp/telegram-api && chown -R app:app /app /tmp/telegram-api
USER app
CMD ["python", "run_bots.py"]
