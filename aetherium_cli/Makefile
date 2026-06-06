.PHONY: install test doctor demo

install:
	python -m pip install -e .

test:
	python -m unittest discover -s tests

doctor:
	python -m aetherium_cli.cli doctor

demo:
	python -m aetherium_cli.cli run examples/mission.example.json --db demo.db
