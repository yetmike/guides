FROM python:3.15
WORKDIR /app
COPY . .
ARG GITHUB_TOKEN
RUN apt-get update && apt-get install -y curl
RUN pip install -r requirements.txt
RUN test -n "$GITHUB_TOKEN" && echo "private index login ok"
EXPOSE 8000
CMD uvicorn main:app --host 0.0.0.0 --port 8000
