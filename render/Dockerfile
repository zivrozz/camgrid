FROM python:3.12-alpine

RUN apk add --no-cache openssl \
  && pip install --no-cache-dir pyyaml==6.0.2 jinja2==3.1.4

COPY render.py /render.py

ENTRYPOINT ["python", "/render.py"]
