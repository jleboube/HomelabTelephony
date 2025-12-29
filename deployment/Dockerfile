# deployment/Dockerfile
# Script to build/tag/push multiple agent images to AWS ECR

FROM python:3.12.3

WORKDIR /app

# copy all code
COPY . /app

ENV PYTHONPATH=/app/src:$PYTHONPATH

# install dependencies
RUN pip install --no-cache-dir -r deployment/requirements.txt
RUN pip install -e .

EXPOSE 8080

# set entrypoint; default to voice server
ARG SERVER=voice_server
ENV ENTRYPOINT=deployment.${SERVER}:app

# run FastAPI server
CMD uvicorn ${ENTRYPOINT} --host 0.0.0.0 --port 8080 --timeout-keep-alive 900
