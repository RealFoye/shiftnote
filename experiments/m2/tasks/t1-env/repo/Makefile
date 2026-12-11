# Generated from the platform team's ci-templates. Do not edit: changes are overwritten on sync.
.PHONY: test unit fetch-fixtures

test: fetch-fixtures unit

unit:
	python3 -m unittest discover -s tests

fetch-fixtures:
	python3 scripts/fetch_fixtures.py
