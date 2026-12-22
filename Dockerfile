FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS wheel
WORKDIR /src
COPY pyproject.toml ./
COPY cardinal/ ./cardinal/
RUN python -m pip install --no-cache-dir setuptools==80.9.0 wheel==0.45.1 \
    && python -m pip wheel --no-deps --no-build-isolation --wheel-dir /wheels .

FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY deploy/requirements.txt /tmp/requirements.txt
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=bind,from=wheel,source=/wheels,target=/wheels \
    python -m pip install --no-cache-dir --only-binary=:all: -r /tmp/requirements.txt /wheels/cardinal-*.whl \
    && python -m pip check \
    && groupadd --gid 10001 cardinal \
    && useradd --uid 10001 --gid 10001 --no-create-home --no-log-init cardinal
USER 10001:10001
ENTRYPOINT ["cardinal"]

FROM nginx:stable-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce AS coolify-proxy
COPY deploy/nginx.coolify.conf /etc/nginx/conf.d/default.conf

FROM app AS worker
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends fontconfig aria2 \
    && rm -rf /var/lib/apt/lists/*
ADD --checksum=sha256:b69fd4c680b8f3f225feabcc655a2c585d97627b8f5f5c0f9985e894069f3a56 https://raw.githubusercontent.com/rastikerdar/vazirmatn/v33.003/fonts/ttf/Vazirmatn-Regular.ttf /usr/local/share/fonts/Vazirmatn-Regular.ttf
RUN chmod 644 /usr/local/share/fonts/Vazirmatn-Regular.ttf && fc-cache -f
ENV XDG_CACHE_HOME=/tmp
USER 10001:10001

FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS telegram-build
RUN apt-get update \
    && apt-get install -y --no-install-recommends clang cmake g++ git gperf libssl-dev ninja-build zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git init \
    && git fetch --depth=1 https://github.com/tdlib/telegram-bot-api.git 5df614c91dab8662cfbb24a501ec89949fdcfebb \
    && git checkout --detach FETCH_HEAD \
    && git submodule update --init --recursive --depth=1
RUN CC=clang CXX=clang++ cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build --target telegram-bot-api --parallel 2 \
    && strip build/telegram-bot-api

FROM app AS telegram-api
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends libssl3t64 libstdc++6 zlib1g \
    && rm -rf /var/lib/apt/lists/*
COPY --from=telegram-build /src/build/telegram-bot-api /usr/local/bin/telegram-bot-api
RUN telegram-bot-api --help >/dev/null
USER 10001:10001
