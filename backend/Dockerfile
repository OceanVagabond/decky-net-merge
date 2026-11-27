# Pure-Go static build (CGO_ENABLED=0) targeting SteamOS Linux x86_64.
# Because net-merge uses pure Go on Linux (netlink + godbus), the resulting
# ELF binary has zero dynamic libc dependencies and runs across all SteamOS channels.
FROM golang:1.27-bookworm

ENV GOTOOLCHAIN=auto \
    CGO_ENABLED=0 \
    GOOS=linux \
    GOARCH=amd64

# entrypoint.sh must always be located in the /backend folder for decky-cli
ENTRYPOINT [ "/backend/entrypoint.sh" ]
