FROM docker:29-dind
RUN apk add --no-cache python3 py3-pytest
COPY run.sh /usr/local/bin/run-inventory-smoke
ENTRYPOINT ["sh", "/usr/local/bin/run-inventory-smoke"]
