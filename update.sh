#!/usr/bin/env bash
set -Eeuo pipefail

readonly SERVICE_NAME="daylight-wallpaper.service"
readonly PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
readonly SETTINGS_FILE="$PROJECT_DIR/daylight-settings.json"
readonly CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/daylight-wallpaper"

die() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

command -v git >/dev/null 2>&1 || die "git is required."
command -v systemctl >/dev/null 2>&1 || die "systemctl is required."
command -v python3 >/dev/null 2>&1 || die "python3 is required."
git -C "$PROJECT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
  || die "The application directory is not a Git repository."
branch="$(git -C "$PROJECT_DIR" branch --show-current)"
[[ -n "$branch" ]] || die "Cannot update while HEAD is detached."
remote="$(git -C "$PROJECT_DIR" config --get "branch.$branch.remote" || true)"
merge_ref="$(git -C "$PROJECT_DIR" config --get "branch.$branch.merge" || true)"
[[ "$remote" == "origin" && "$merge_ref" == refs/heads/* ]] \
  || die "The current branch must track a branch on the origin remote."
systemctl --user cat "$SERVICE_NAME" >/dev/null 2>&1 \
  || die "The $SERVICE_NAME user service is not installed."

service_stopped=false
settings_backup=""
settings_restored=false
restore_service() {
  local status=$?
  trap - EXIT
  if [[ -n "$settings_backup" && "$settings_restored" == false ]]; then
    if cp -p -- "$settings_backup" "$SETTINGS_FILE"; then
      settings_restored=true
    else
      printf 'Error: Could not restore customized settings from %s.\n' "$settings_backup" >&2
      ((status != 0)) || status=1
    fi
  fi
  if [[ "$service_stopped" == true ]]; then
    printf 'Starting the server...\n' >&2
    if ! systemctl --user start "$SERVICE_NAME"; then
      printf 'Error: Could not restart %s.\n' "$SERVICE_NAME" >&2
      ((status != 0)) || status=1
    fi
  fi
  exit "$status"
}
trap restore_service EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

printf 'Stopping %s...\n' "$SERVICE_NAME"
systemctl --user stop "$SERVICE_NAME"
service_stopped=true

backup_id="$(date +%Y%m%d-%H%M%S)-$$"
backup_dir="$CONFIG_DIR/backups"
mkdir -p -- "$backup_dir"
if [[ -f "$SETTINGS_FILE" ]]; then
  backup_candidate="$backup_dir/daylight-settings-$backup_id.json"
  cp -p -- "$SETTINGS_FILE" "$backup_candidate"
  settings_backup="$backup_candidate"
  printf 'Backed up customized settings to %s\n' "$settings_backup"
fi

if [[ -n "$(git -C "$PROJECT_DIR" status --porcelain --untracked-files=all)" ]]; then
  printf 'Backing up local application changes in Git stash...\n'
  git -C "$PROJECT_DIR" stash push --include-untracked \
    -m "Daylight updater backup $backup_id"
  stash_commit="$(git -C "$PROJECT_DIR" rev-parse --verify refs/stash)"
  printf 'Local changes are preserved in Git stash %s.\n' "$stash_commit"
fi

printf 'Fetching the latest version from GitHub...\n'
git -C "$PROJECT_DIR" fetch origin "$merge_ref"
fetched_commit="$(git -C "$PROJECT_DIR" rev-parse --verify FETCH_HEAD)"
current_commit="$(git -C "$PROJECT_DIR" rev-parse HEAD)"
if [[ "$current_commit" != "$fetched_commit" ]]; then
  backup_ref="refs/daylight-update-backups/$backup_id"
  git -C "$PROJECT_DIR" update-ref "$backup_ref" "$current_commit"
  printf 'Preserved previous commit at %s.\n' "$backup_ref"
fi

printf 'Replacing application files with the GitHub version...\n'
git -C "$PROJECT_DIR" reset --hard "$fetched_commit"

if [[ -n "$settings_backup" ]]; then
  python3 "$PROJECT_DIR/setup_settings.py" --import "$settings_backup"
else
  python3 "$PROJECT_DIR/setup_settings.py" --defaults
fi
settings_restored=true

printf 'Starting %s...\n' "$SERVICE_NAME"
systemctl --user start "$SERVICE_NAME"
service_stopped=false
printf 'Daylight has been updated and restarted.\n'
