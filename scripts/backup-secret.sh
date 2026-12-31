# Sourced by the backup and restore scripts.
if [[ -n "${BACKUP_PASSPHRASE_FILE:-}" ]]; then
  passphrase=$(<"$BACKUP_PASSPHRASE_FILE")
else
  passphrase="${BACKUP_PASSPHRASE:-}"
fi
unset BACKUP_PASSPHRASE
if [[ -z "$passphrase" || "$passphrase" == *$'\n'* ]]; then
  echo "Provide a single-line BACKUP_PASSPHRASE_FILE or BACKUP_PASSPHRASE" >&2
  exit 1
fi
