#!/usr/bin/env bash
set -Eeuo pipefail

menu_dir="$HOME/.e/e/applications/menu"

find_desktop_file() {
  local desktop_id
  for desktop_id in "$@"; do
    if [[ -f "$HOME/.local/share/applications/$desktop_id" ]]; then
      printf '%s\n' "$desktop_id"
      return 0
    fi
    if [[ -f "/usr/local/share/applications/$desktop_id" ||
          -f "/usr/share/applications/$desktop_id" ]]; then
      printf '%s\n' "$desktop_id"
      return 0
    fi
  done
  return 1
}

terminology_id="$(find_desktop_file terminology.desktop)" || {
  echo "Could not find terminology.desktop" >&2
  exit 1
}
chromium_id="$(find_desktop_file chromium.desktop chromium_chromium.desktop \
  chromium-browser.desktop google-chrome.desktop)" || {
  echo "Could not find a Chromium desktop entry" >&2
  exit 1
}

mkdir -p "$menu_dir"
menu_file="$menu_dir/favorite.menu"
temporary_file="$(mktemp "$menu_dir/.favorite.menu.XXXXXX")"
trap 'rm -f "$temporary_file"' EXIT

cat >"$temporary_file" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE Menu PUBLIC "-//freedesktop//DTD Menu 1.0//EN" "http://standards.freedesktop.org/menu-spec/menu-1.0.dtd">
<Menu>
  <Name>Favorites</Name>
  <DefaultAppDirs/>
  <DefaultDirectoryDirs/>
  <Include>
    <Filename>$terminology_id</Filename>
    <Filename>$chromium_id</Filename>
  </Include>
</Menu>
EOF

mv -f "$temporary_file" "$menu_file"
trap - EXIT

echo "Enlightenment application menu now contains:"
echo "  $terminology_id"
echo "  $chromium_id"
echo
echo "Settings, Logout, and Shutdown remain in Enlightenment's main menu."
echo "Restart Enlightenment or log in again to reload the menu."
