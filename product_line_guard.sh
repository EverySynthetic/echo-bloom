#!/usr/bin/env bash
# Echo Bloom product-line guard (2026-11-29).
# KinLife installs carry PRODUCT_LINE=kinlife next to scripts/.
# Customer Echo installers, deploy, and uninstallers must refuse those trees
# so they never overwrite house scripts (the 11-03 trap).
#
# Source this file, then call:
#   echo_bloom_data_dir                -> prints the share dir
#   product_line_read <data_dir>       -> prints kinlife|echo|"" 
#   product_line_refuse_kinlife <dir>  -> exits 1 if kinlife (install/deploy)
#   product_line_refuse_uninstall <dir>-> exits 1 if kinlife unless KINLIFE_UNINSTALL=1
#   product_line_write <dir> <line>    -> writes PRODUCT_LINE (echo|kinlife)

echo_bloom_data_dir() {
  if [ -n "${ECHO_BLOOM_DATA_DIR:-}" ]; then
    printf '%s\n' "$ECHO_BLOOM_DATA_DIR"
  else
    printf '%s\n' "${XDG_DATA_HOME:-$HOME/.local/share}/echo_bloom"
  fi
}

product_line_read() {
  local data="${1:-}"
  local f="$data/PRODUCT_LINE"
  [ -n "$data" ] || { printf '\n'; return 0; }
  [ -f "$f" ] || { printf '\n'; return 0; }
  # first non-empty token, lowercased; comments (#...) ignored
  local line
  line=$(grep -v '^[[:space:]]*#' "$f" 2>/dev/null | head -1 | tr -d '\r' | tr '[:upper:]' '[:lower:]' | awk '{print $1}')
  printf '%s\n' "${line:-}"
}

product_line_refuse_kinlife() {
  local data="${1:-}"
  local line
  line=$(product_line_read "$data")
  if [ "$line" = "kinlife" ]; then
    echo "" >&2
    echo "  This is a KinLife install. Echo Bloom's installer will not touch it." >&2
    echo "  (PRODUCT_LINE=kinlife in $data)" >&2
    echo "" >&2
    return 1
  fi
  return 0
}

product_line_refuse_uninstall() {
  local data="${1:-}"
  local line
  line=$(product_line_read "$data")
  if [ "$line" = "kinlife" ] && [ "${KINLIFE_UNINSTALL:-}" != "1" ]; then
    echo "" >&2
    echo "  This is a KinLife install. Echo Bloom's uninstaller will not touch it." >&2
    echo "  (PRODUCT_LINE=kinlife in $data)" >&2
    echo "" >&2
    return 1
  fi
  return 0
}

product_line_write() {
  local data="${1:-}"
  local line="${2:-}"
  [ -n "$data" ] && [ -n "$line" ] || return 1
  mkdir -p "$data" || return 1
  printf '%s\n' "$line" > "$data/PRODUCT_LINE"
}
