#!/usr/bin/env bash
set -Eeuo pipefail

readonly SERVICE_NAME="daylight-wallpaper.service"
readonly PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"

die() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

command -v git >/dev/null 2>&1 || die "git is required."
command -v systemctl >/dev/null 2>&1 || die "systemctl is required."
git -C "$PROJECT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
  || die "The application directory is not a Git repository."
git -C "$PROJECT_DIR" rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' >/dev/null 2>&1 \
  || die "The current branch has no upstream configured."
systemctl --user cat "$SERVICE_NAME" >/dev/null 2>&1 \
  || die "The $SERVICE_NAME user service is not installed."

if [[ -n "$(git -C "$PROJECT_DIR" status --porcelain --untracked-files=all)" ]]; then
  die "The application directory has local changes. Commit, stash, or remove them before updating."
fi

service_stopped=false
restore_service() {
  local status=$?
  trap - EXIT
  if [[ "$service_stopped" == true ]]; then
    printf 'Restarting the server with the current application version...\n' >&2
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

printf 'Getting the latest application version...\n'
git -C "$PROJECT_DIR" pull --ff-only

printf 'Starting %s...\n' "$SERVICE_NAME"
systemctl --user start "$SERVICE_NAME"
service_stopped=false
printf 'Daylight has been updated and restarted.\n'
