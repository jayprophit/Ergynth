#!/usr/bin/env bash
# Checkout for a SHA-256 (object-format) repository on GitHub Actions.
#
# actions/checkout initialises a SHA-1 repository, and a SHA-1 client cannot
# fetch from a SHA-256 remote ("mismatched algorithms: client sha1; server
# sha256"). Git also refuses to fetch a raw object id from such a remote, so
# the default checkout fails either way. Initialise with --object-format=sha256
# and fetch the branch/PR ref given by the runner instead.
set -euo pipefail

git init -q --object-format=sha256 .
git remote add origin "https://github.com/${GITHUB_REPOSITORY}.git"
# The repository is public, so a shallow anonymous fetch of the ref is enough
# for tests and builds. Never echo credentials or the URL.
git fetch -q --depth=1 origin "${GITHUB_REF}"
git checkout -q FETCH_HEAD
echo "checked out ${GITHUB_SHA} as $(git rev-parse --short=12 HEAD) (object-format: $(git rev-parse --show-object-format))"
