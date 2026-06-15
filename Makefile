# Makefile for the local Claude Code OpenTelemetry stack.
#
# Usage:
#   make start                         # create/start the stack
#   make stop                          # stop containers only; keep containers and data
#   make destroy                       # remove containers, networks, volumes, and local built images
#   make destroy DESTROY_RMI=all       # also remove pulled images used by the compose file
#   make destroy DESTROY_RMI=          # remove containers/networks/volumes, but keep images
#   make endpoints                     # print local service endpoints
#   make smoke-test                    # validate the local stack endpoints

SHELL := /bin/bash
.SHELLFLAGS := -e -o pipefail -c

COMPOSE ?= docker compose
UP_FLAGS ?= -d --build --remove-orphans
DESTROY_RMI ?= local

.PHONY: start stop destroy endpoints print-endpoints smoke smoke-test

start:
	$(COMPOSE) up $(UP_FLAGS)
	$(COMPOSE) rm -sf tempo-init otelcol-init || true

stop:
	$(COMPOSE) stop

destroy:
	$(COMPOSE) down --volumes --remove-orphans $(if $(strip $(DESTROY_RMI)),--rmi $(DESTROY_RMI),)

endpoints print-endpoints:
	./scripts/print-endpoints.sh

smoke smoke-test:
	./scripts/smoke-test.sh
