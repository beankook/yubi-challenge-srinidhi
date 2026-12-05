IMAGE ?= voiceaudit:latest
OUT   ?= $(CURDIR)/out

.PHONY: run build test local audit clean

## One command: build the image, run tests + end-to-end demo, write ./out
run: build
	mkdir -p $(OUT) && chmod 777 $(OUT)
	docker run --rm -v $(OUT):/app/out $(IMAGE)

build:
	docker build -t $(IMAGE) .

test: build
	docker run --rm $(IMAGE) python -m pytest -q -p no:cacheprovider

## Without Docker (needs Python 3.11+): pinned install into .venv, then run
local:
	python3 -m venv .venv
	.venv/bin/pip install --require-hashes -r requirements.lock
	PYTHONPATH=src .venv/bin/python -m pytest -q
	PYTHONPATH=src .venv/bin/python -m voiceaudit demo --n 20000 --out out

## Audit your own JSONL file: make audit INPUT=path/to/calls.jsonl
audit: build
	mkdir -p $(OUT) && chmod 777 $(OUT)
	docker run --rm -v $(OUT):/app/out -v $(abspath $(INPUT)):/app/input.jsonl:ro $(IMAGE) \
	  python -m voiceaudit audit --input /app/input.jsonl --out /app/out

clean:
	rm -rf out .pytest_cache .hypothesis
