#!/usr/bin/env sh
# Universal deploy decryptor - works in any Linux build (Render, Vercel, Docker),
# for ANY stack (Node, Java, Go...). Copy this into a project and run it in the
# build/start step. It needs exactly ONE thing: the AGE_KEY env var.
#
#   secrets.env.age  (committed in the project, encrypted)  -->  .env  (plaintext, build-only)
#
# Usage:  sh load-secrets.sh [encrypted-file] [output-file]
#   defaults: secrets.env.age -> .env
set -e

AGE_VERSION=1.2.1
ENC_FILE="${1:-secrets.env.age}"
OUT_FILE="${2:-.env}"

# No key configured -> skip quietly and let the app use the host's own env vars.
# (This keeps a deploy from breaking before the vault is fully wired up.)
if [ -z "$AGE_KEY" ]; then
  echo "load-secrets: AGE_KEY not set - skipping vault, using host env vars"
  exit 0
fi
# Key is set but the encrypted file is missing -> that's a real misconfiguration.
if [ ! -f "$ENC_FILE" ]; then
  echo "load-secrets: AGE_KEY is set but $ENC_FILE not found" >&2
  exit 1
fi

# Fetch the age binary (static, no deps) into ./.agebin
if [ ! -x ./.agebin/age ]; then
  mkdir -p .agebin
  curl -sSL "https://github.com/FiloSottile/age/releases/download/v${AGE_VERSION}/age-v${AGE_VERSION}-linux-amd64.tar.gz" \
    | tar xz -C .agebin --strip-components=1 age/age
fi

# Write the key to a temp file, decrypt, then shred the key.
printf '%s\n' "$AGE_KEY" > .age_key.tmp
./.agebin/age -d -i .age_key.tmp "$ENC_FILE" > "$OUT_FILE.raw"
rm -f .age_key.tmp

# Normalize line endings. A vault sealed from a Windows-edited file carries CRLF,
# and a trailing \r rides onto every value once the .env is sourced - which
# silently breaks exact-match checks (passphrase comparison, S3 request signing).
# Strip CR so every value is clean, whatever the source file's line endings were.
# (Temp file, not a pipe: a pipe would hide a decryption failure from `set -e`.)
tr -d '\r' < "$OUT_FILE.raw" > "$OUT_FILE"
rm -f "$OUT_FILE.raw"

echo "load-secrets: wrote $OUT_FILE"
