FROM python:3.12-slim

# Pinned: the image tag is a hash of this directory, so a bump rebuilds it.
RUN pip install --no-cache-dir pandas==2.2.3 numpy==2.1.3 matplotlib==3.9.2 \
    && apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# The font cache is built now: at run time the file system is read-only and /tmp is empty.
ENV MPLBACKEND=Agg MPLCONFIGDIR=/opt/mpl HOME=/tmp PYTHONDONTWRITEBYTECODE=1
RUN mkdir /opt/mpl && python -c "import matplotlib.pyplot, pandas" && chmod -R a+rX /opt/mpl

COPY stocky.py runner.py /app/
WORKDIR /app
ENTRYPOINT ["python", "/app/runner.py"]
