FROM python:3.13-slim

WORKDIR /app

# Git is needed for post-edit git_audit drift checks
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml requirements.txt README.md LICENSE ./
COPY strand ./strand

RUN pip install --no-cache-dir -e .

ENV STRAND_PROJECT_ROOT=/workspace

ENTRYPOINT ["python", "-m", "strand"]
