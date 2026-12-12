# One container for Render's free plan: C++ engine on 127.0.0.1, FastAPI gateway on $PORT.
# Query encoding uses ONNX Runtime, so PyTorch is not installed.

FROM debian:trixie-slim AS engine
RUN apt-get update && apt-get install -y --no-install-recommends cmake ninja-build g++ libboost-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY CMakeLists.txt .
COPY engine engine
COPY benchmarks/search_allocations.cpp benchmarks/
RUN cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF \
    && cmake --build build --target catalog-server

FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web .
RUN npm run build

FROM debian:trixie-slim AS assets
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
# Prebuilt ESCI 10k runtime data (Apache 2.0, see the release notes for attribution).
ARG DATA_URL=https://github.com/zaid-brk/catalog-search/releases/download/data-esci-10000-v1/esci-10000-runtime.tar.gz
ARG DATA_SHA256=e32a57be8ebfffb402da9ca4b1a2c94cbc796df91f6637b751cb3db9b58287a9
# Official ONNX export of the MiniLM revision the index was built with.
ARG MODEL_URL=https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41
WORKDIR /out
RUN curl -fsSL -o data.tar.gz "$DATA_URL" \
    && echo "$DATA_SHA256  data.tar.gz" | sha256sum -c - \
    && mkdir data && tar -xzf data.tar.gz -C data --strip-components=1 && rm data.tar.gz \
    && mkdir -p model/onnx \
    && curl -fsSL -o model/onnx/model.onnx "$MODEL_URL/onnx/model.onnx" \
    && curl -fsSL -o model/tokenizer.json "$MODEL_URL/tokenizer.json" \
    && printf '%s\n' \
       "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452  model/onnx/model.onnx" \
       "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037  model/tokenizer.json" \
       | sha256sum -c -

FROM python:3.11-slim-trixie
RUN pip install --no-cache-dir "numpy>=1.26,<3" "fastapi>=0.115,<1" "uvicorn>=0.30,<1" "httpx>=0.27,<1" \
    "onnxruntime>=1.18,<2" "tokenizers>=0.19,<1" \
    && useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=engine /src/build/catalog-server bin/
COPY --from=web /web/dist web/dist
COPY --from=assets /out/data data
COPY --from=assets /out/model model
COPY python python
COPY scripts/docker-start.sh bin/
USER app
ENV PYTHONPATH=/app/python PYTHONUNBUFFERED=1 PORT=10000
EXPOSE 10000
CMD ["/app/bin/docker-start.sh"]
