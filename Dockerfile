FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY src/ ./src/
COPY config/ ./config/

# Create data directory
RUN mkdir -p /app/data

# Environment
ENV PYTHONUNBUFFERED=1

# Expose port
EXPOSE 8318

# Run the application
CMD ["python", "-m", "src.main", "--host", "0.0.0.0", "--port", "8318"]
