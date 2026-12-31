#!/usr/bin/env bash
set -e

# Add coloring
CNORM="\x1B[0m"   # normal
CFAIL="\x1B[31m"  # red
CINFO="\x1B[96m"  # cyan
CWARN="\x1B[93m"  # yellow

# If you want full pytest output run as
# DEBUG=1 scripts/local-testing.sh

REPO_NAME="plugwise_usb"
VENV_DIR=".venv"
SETUP_ONLY=false

if [ "${1:-}" = "--setup-only" ]; then
	SETUP_ONLY=true
	shift
elif [ "$#" -gt 0 ]; then
	echo "Usage: $0 [--setup-only]" >&2
	exit 2
fi

# Ensure environment is set-up

# 20250613 Copied from HA-core and shell-check adjusted and modified for local use
set -e

if [ -z "$VIRTUAL_ENV" ]; then
  python_version=$(python3 --version | cut -d ' ' -f 2 | cut -d . -f 1,2)
  venv_python_version=""
  if [ -x "${VENV_DIR}/bin/python" ]; then
    venv_python_version=$(
      "${VENV_DIR}/bin/python" --version 2>/dev/null |
        cut -d ' ' -f 2 |
        cut -d . -f 1,2
    ) || true
  fi
  if [ "${venv_python_version}" != "${python_version}" ]; then
    echo -e "${CINFO}Creating ${VENV_DIR} for Python ${python_version}${CNORM}"
    if [ -x "$(command -v uv)" ]; then
      uv venv --seed --clear "${VENV_DIR}"
    else
      python3 -m venv --clear "${VENV_DIR}"
    fi
  fi
  # shellcheck disable=SC1091 # ingesting virtualenv
  source "${VENV_DIR}/bin/activate"
fi

if ! [ -x "$(command -v uv)" ]; then
  python3 -m pip install uv
fi
# /20250613

# Install commit requirements
uv pip install -q --upgrade --only-binary=:all: prek

# Install pre-commit hook
if [ "${SETUP_ONLY}" = false ]; then
	prek install
fi


echo -e "${CINFO}Installing pip modules (using uv)${CNORM}"
echo ""
echo -e "${CINFO} - HA requirements (core and test)${CNORM}"
uv pip install -q --upgrade --only-binary=:all: -r requirements_commit.txt -r requirements_test.txt

# When using test.py prettier makes multi-line, so parse the manifest as JSON.
mapfile -t modules < <(
	python3 -c 'import json; import sys; from pathlib import Path; print("\n".join(json.loads(Path(sys.argv[1]).read_text())["requirements"]))' \
		"custom_components/${REPO_NAME}/manifest.json"
)
if [ "${#modules[@]}" -eq 0 ]; then
	echo -e "${CFAIL}No requirements found in the integration manifest${CNORM}" >&2
	exit 1
fi
echo -e "${CINFO}Checking manifest for current python-${REPO_NAME} to install: ${modules[*]}${CNORM}"
echo ""
uv pip install -q --upgrade "${modules[@]}"

if [ "${SETUP_ONLY}" = true ]; then
	echo -e "${CINFO}Development environment setup complete${CNORM}"
	exit 0
fi

debug_params=""
if [ -n "${DEBUG}" ] ; then
	debug_params="-rpP --log-cli-level=DEBUG"
fi
# shellcheck disable=SC2086
pytest ${debug_params} tests/ --snapshot-update  --cov='.' --no-cov-on-fail --cov-report term-missing || exit

echo -e "${CINFO}... ruff-ing component...${CNORM}"
ruff check --fix custom_components/${REPO_NAME}/*py || echo -e "${CWARN}Ruff applied autofixes${CNORM}"
echo -e "${CINFO}... ruff-ing tests...${CNORM}"
ruff check --fix tests/*py || echo -e "${CWARN}Ruff applied autofixes${CNORM}"

echo -e "${CFAIL}... SKIPPING pylint-ing component...${CNORM}"
#echo -e "${CINFO}... pylint-ing component...${CNORM}"
#pylint -j 0 --ignore-missing-annotations=y custom_components/${REPO_NAME}/*py tests/*.py || (echo -e "${CFAIL}Linting issue, exiting cowardly${CNORM}"; exit 1)

echo -e "${CFAIL}... SKIPPING mypy ...${CNORM}"
#echo -e "${CINFO}... mypy ...${CNORM}"
#mypy custom_components/${REPO_NAME}/*.py || exit

#echo -e "${CINFO}... markdownlint ...${CNORM}"
#prek run --all-files --hook-stage manual markdownlint
