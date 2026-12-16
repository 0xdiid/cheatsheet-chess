FROM python:3.12-slim
RUN pip install --no-cache-dir chess==1.11.2
ENV PYTHONDONTWRITEBYTECODE=1
USER 65534:65534
WORKDIR /policy
