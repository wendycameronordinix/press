PYTHON ?= python3
BOOK ?= ../evolveordie
VOICE ?= bf_emma

.PHONY: lint test demo book clean \
        demo-validate demo-pdf demo-epub demo-kindle demo-audio \
        book-validate book-pdf book-epub book-kindle book-audio

lint:
	flake8 scripts tests

test: lint
	pytest

# --- Demo book: individual targets ---

demo-validate:
	$(PYTHON) scripts/validate.py --book-dir demo

demo-pdf: demo-validate
	$(PYTHON) scripts/build_pdf.py --book-dir demo --skip-validate

demo-epub: demo-validate
	$(PYTHON) scripts/build_epub.py --book-dir demo --skip-validate

demo-kindle: demo-validate
	$(PYTHON) scripts/build_kindle.py --book-dir demo --skip-validate

demo-audio: demo-validate
	$(PYTHON) -u scripts/build_audio.py --book-dir demo --engine kokoro --voice $(VOICE) --skip-validate

# --- Demo book: build all ---
demo: demo-pdf demo-epub demo-kindle demo-audio

# --- Real book: individual targets ---

book-validate:
	$(PYTHON) scripts/validate.py --book-dir $(BOOK)

book-pdf: book-validate
	$(PYTHON) scripts/build_pdf.py --book-dir $(BOOK) --skip-validate

book-epub: book-validate
	$(PYTHON) scripts/build_epub.py --book-dir $(BOOK) --skip-validate

book-kindle: book-validate
	$(PYTHON) scripts/build_kindle.py --book-dir $(BOOK) --skip-validate

book-audio: book-validate
	$(PYTHON) -u scripts/build_audio.py --book-dir $(BOOK) --engine kokoro --voice $(VOICE) --skip-validate

# --- Real book: build all ---
book: book-pdf book-epub book-kindle book-audio

clean:
	rm -rf dist/demo .pytest_cache **/__pycache__