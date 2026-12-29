FROM python:3.13-slim

# Install only the package. The target project is mounted at runtime.
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src/cortex/ ./src/cortex/
RUN pip install --no-cache-dir .

WORKDIR /workspace
CMD ["cortex"]
