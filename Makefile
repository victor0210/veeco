.PHONY: setup dev verify verify-quick verify-staged test ui-smoke dist-mac bump-version wt-new wt-list wt-env wt-clean release-check

setup:
	bash scripts/setup-dev.sh

dev: setup
	python3 app.py serve

verify:
	bash scripts/verify.sh --ci

verify-quick:
	bash scripts/verify.sh --quick

verify-staged:
	bash scripts/verify.sh --staged

test: verify

ui-smoke:
	APLIOT_UI_SCREENSHOTS=/tmp/veeco-ui-shots PYTHONPATH=. python3 tests/ui_smoke.py

dist-mac:
	npm --prefix desktop/electron run dist:mac

bump-version:
	@if [ -z "$(VERSION)" ]; then echo "Usage: make bump-version VERSION=X.Y.Z"; exit 1; fi
	python3 scripts/bump-version.py "$(VERSION)"

wt-new:
	@if [ -z "$(BRANCH)" ]; then echo "Usage: make wt-new BRANCH=feat/<scope>-<slug> [BASE=origin/master]"; exit 1; fi
	bash scripts/wt.sh new "$(BRANCH)" $(BASE)

wt-list:
	bash scripts/wt.sh list

wt-env:
	bash scripts/wt.sh env $(BRANCH)

wt-clean:
	@if [ "$(APPLY)" = "1" ]; then bash scripts/wt.sh clean --apply; else bash scripts/wt.sh clean; fi

release-check:
	python3 scripts/release-prepare.py check $(if $(TAG),--tag "$(TAG)",)
