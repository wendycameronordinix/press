PYTHON ?= python3
BOOK ?= ../evolveordie
VOICE ?= bf_emma

.PHONY: lint test demo book clean

lint:
	flake8 scripts tests

test: lint
	pytest

demo:
	$(PYTHON) scripts/validate.py --book-dir demo
	$(PYTHON) scripts/build-pdf.py --book-dir demo --skip-validate
	$(PYTHON) scripts/build-epub.py --book-dir demo --skip-validate
	$(PYTHON) scripts/build-kindle.py --book-dir demo --skip-validate
	$(PYTHON) -u scripts/build-audio.py --book-dir demo --engine kokoro --voice $(VOICE) --skip-validate

book:
	$(PYTHON) scripts/validate.py --book-dir $(BOOK)
	$(PYTHON) scripts/build-pdf.py --book-dir $(BOOK) --skip-validate
	$(PYTHON) scripts/build-epub.py --book-dir $(BOOK) --skip-validate
	$(PYTHON) scripts/build-kindle.py --book-dir $(BOOK) --skip-validate
	$(PYTHON) -u scripts/build-audio.py --book-dir $(BOOK) --engine kokoro --voice $(VOICE) --skip-validate

clean:
	rm -rf dist/demo .pytest_cache **/__pycache__
