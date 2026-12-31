#!/bin/sh
# Daily copies of the database and photos. Runs in the "backup" service of compose.prod.yaml.
#   backup.sh loop                   one copy a day, the last KEEP are kept
#   backup.sh once                   one copy right now
#   backup.sh restore road-….tar.gz  bring a copy back (stop the app first)
set -eu

DIR=${BACKUP_DIR:-/backups}
PHOTOS=${PHOTOS_DIR:-/photos}
KEEP=${BACKUP_KEEP:-7}
DB=road_priority

copies() { ls -1 "$DIR" 2>/dev/null | grep '^road-.*\.tar\.gz$' | sort -r || true; }

once() {
  work=$(mktemp -d)
  name="road-$(date +%Y-%m-%d-%H%M%S).tar.gz"
  if pg_dump -Fc -d "$DB" -f "$work/db.dump" &&
    tar -czf "$DIR/.$name" -C "$work" db.dump -C "$PHOTOS" . &&
    mv "$DIR/.$name" "$DIR/$name"; then
    # The name goes to a file, so that downloading needs no guessing.
    echo "$name" > "$DIR/latest.txt"
    copies | tail -n +$((KEEP + 1)) | while read -r old; do rm -f "$DIR/$old"; done
    echo "Backup is ready: $name, $(du -h "$DIR/$name" | cut -f1)"
    result=0
  else
    echo "Backup FAILED, earlier copies are untouched" >&2
    rm -f "$DIR/.$name"
    result=1
  fi
  rm -rf "$work"
  return $result
}

loop() {
  while true; do
    # A restart of the server or an update does not make extra copies.
    if [ -z "$(find "$DIR" -name 'road-*.tar.gz' -mmin -1430)" ]; then
      once || { sleep 600; continue; }
    fi
    sleep 1800
  done
}

restore() {
  file="$DIR/$(basename "$1")"
  work=$(mktemp -d)
  tar -xzf "$file" -C "$work"
  # Into a new database first: if the copy is damaged, the current data stays.
  dropdb --if-exists --force "${DB}_restored"
  createdb -T template0 "${DB}_restored"
  pg_restore --exit-on-error --no-owner -d "${DB}_restored" "$work/db.dump"
  dropdb --if-exists --force "$DB"
  psql -q -d postgres -c "ALTER DATABASE ${DB}_restored RENAME TO $DB"
  rm "$work/db.dump"
  cp -a "$work/." "$PHOTOS/"
  rm -rf "$work"
  echo "Restored from $(basename "$file")"
}

mkdir -p "$DIR"
case "${1:-loop}" in
  loop) loop ;;
  once) once ;;
  restore) restore "${2:?Name the copy: restore road-….tar.gz}" ;;
  *) echo "Unknown command: $1" >&2; exit 2 ;;
esac
