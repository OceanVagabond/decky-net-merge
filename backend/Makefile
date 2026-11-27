.PHONY: all clean

OUT_DIR := $(abspath ./out)
SRC_DIR := ./src/net-merge
VERSION := $(shell cd $(SRC_DIR) 2>/dev/null && git describe --tags --always 2>/dev/null || echo "v0.4.0")

all: $(OUT_DIR)/net-merge

$(OUT_DIR)/net-merge:
	mkdir -p "$(OUT_DIR)"
	cd "$(SRC_DIR)" && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \
		go build -trimpath -ldflags "-s -w -X main.version=$(VERSION)" \
		-o "$(OUT_DIR)/net-merge" ./cmd/net-merge
	chmod 755 "$(OUT_DIR)/net-merge"

clean:
	rm -f "$(OUT_DIR)/net-merge"
