#!/usr/bin/env bash
set -Eeuo pipefail

menu_dir="$HOME/.e/e/applications/menu"

app_dirs() {
  local dir IFS=:
  printf '%s\n' "${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  for dir in ${XDG_DATA_DIRS:-/usr/local/share:/usr/share}; do
    [[ -n "$dir" ]] && printf '%s/applications\n' "${dir%/}"
  done
  printf '%s\n' /var/lib/snapd/desktop/applications /var/lib/flatpak/exports/share/applications
}

find_desktop_file() {
  local desktop_id dir path
  for desktop_id in "$@"; do
    while IFS= read -r dir; do
      path="$dir/$desktop_id"
      [[ -f "$path" ]] || continue
      grep -Eiq '^(NoDisplay|Hidden)[[:space:]]*=[[:space:]]*true[[:space:]]*$' "$path" && continue
      printf '%s\n' "$path"
      return 0
    done < <(app_dirs)
  done
  return 1
}

terminology_path="$(find_desktop_file terminology.desktop)" || {
  echo "Could not find terminology.desktop" >&2
  exit 1
}
chromium_path="$(find_desktop_file chromium.desktop chromium_chromium.desktop \
  chromium-browser.desktop google-chrome.desktop)" || {
  echo "Could not find a Chromium desktop entry" >&2
  exit 1
}
terminology_id="$(basename "$terminology_path")"
chromium_id="$(basename "$chromium_path")"

extra_app_dirs=""
for dir in "$(dirname "$terminology_path")" "$(dirname "$chromium_path")"; do
  case "$dir" in
    "$HOME/.local/share/applications"|/usr/local/share/applications|/usr/share/applications) ;;
    *)
      [[ "$extra_app_dirs" == *"<AppDir>$dir</AppDir>"* ]] || extra_app_dirs+="  <AppDir>$dir</AppDir>"$'\n'
      ;;
  esac
done

write_menu() {
  local dir="$1" file="$2" name="$3" tmp
  mkdir -p "$dir"
  tmp="$(mktemp "$dir/.$file.XXXXXX")"
  trap 'rm -f "$tmp"' RETURN
  cat >"$tmp" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE Menu PUBLIC "-//freedesktop//DTD Menu 1.0//EN" "http://standards.freedesktop.org/menu-spec/menu-spec-1.0.dtd">
<Menu>
  <Name>$name</Name>
  <DefaultAppDirs/>
${extra_app_dirs}  <DefaultDirectoryDirs/>
  <Include>
    <Filename>$terminology_id</Filename>
    <Filename>$chromium_id</Filename>
  </Include>
</Menu>
EOF
  mv -f "$tmp" "$dir/$file"
  trap - RETURN
}

write_menu "$menu_dir" favorite.menu Favorites
write_menu "${XDG_CONFIG_HOME:-$HOME/.config}/menus" applications.menu Applications

echo "Enlightenment application menu now contains:"
echo "  $terminology_id"
echo "  $chromium_id"
echo
echo "Settings, Logout, and Shutdown remain in Enlightenment's main menu."
