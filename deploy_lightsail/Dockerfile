FROM python:3.12-slim

# Prevent interactive prompts and write unbuffered python output
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DEBIAN_FRONTEND=noninteractive

WORKDIR /app

# Install system dependencies (curl, ca-certificates, sqlite3)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    sqlite3 \
    && rm -rf /var/lib/apt/lists/*

# Install python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt uvicorn[standard] python-multipart

# Copy project source code
COPY . /app

# Ensure runtime folders exist
RUN mkdir -p /app/data /app/cache/pdf /app/cache/thumbs /app/sessions /app/logs

# Expose port 8080 (maps to 80 on host)
EXPOSE 8080

# Run LMS streaming portal
CMD ["uvicorn", "web.server:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
