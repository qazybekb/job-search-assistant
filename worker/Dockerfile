FROM python:3.11-slim

WORKDIR /app

# Install Python dependencies (pyproject has no "worker" extra; the old
# ".[worker]" only produced a pip warning)
COPY pyproject.toml .
RUN pip install --no-cache-dir .

# Copy application code (.dockerignore excludes the answer files)
COPY config/ config/
COPY db/ db/
COPY agent/ agent/
# Your profile (search settings and resume PDFs). It is git-ignored, so it is
# only in the image when you build from your own folder; see docs/railway.md.
COPY profile/ profile/
COPY scripts/init_db.py scripts/init_db.py

CMD ["python", "-m", "agent.worker"]
