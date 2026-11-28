# Static Linux amd64 build (CGO_ENABLED=0)
FROM golang:1.27-bookworm

ENV GOTOOLCHAIN=auto \
    CGO_ENABLED=0 \
    GOOS=linux \
    GOARCH=amd64

# entrypoint.sh must always be located in the /backend folder for decky-cli
ENTRYPOINT [ "/backend/entrypoint.sh" ]
