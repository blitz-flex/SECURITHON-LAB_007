FROM python:3.14-slim

WORKDIR /app

# Install system dependencies needed for compiling packages and PostgreSQL drivers
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install python packages
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the application files
COPY . .

# The process may write its data and the lab catalogs that administrators edit. The catalogs move out of
# the package: whoever can write next to the code can add a module that the next start would run.
RUN useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin app \
    && chmod -R a+rX . \
    && mkdir -p data catalogs \
    && mv app/api/v1/endpoints/*curriculum.json catalogs/ \
    && ln -s /app/catalogs/*.json app/api/v1/endpoints/ \
    && chown -R app:app data catalogs
USER 10001:10001

# Expose port 8000 for FastAPI
EXPOSE 8000

# Start FastAPI application using uvicorn
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
