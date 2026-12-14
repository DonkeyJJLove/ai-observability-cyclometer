# Experimental, synthetic lab only. Pin the verified base digest for a recorded run.
ARG PYTHON_BASE=python:3.13-slim
FROM ${PYTHON_BASE}

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY ai_observatory ./ai_observatory
# The lab imports the exact checked-out sources. Package installation is tested
# separately by the existing cross-platform workflow. No build-time pip fetch.
COPY labs ./labs
COPY tests ./tests
USER 10001:10001
CMD ["python", "-m", "unittest", "-q", "tests.test_adaptive_lab"]
