#!/usr/bin/env bash
set -Eeuo pipefail

menu_dir="$HOME/.e/e/applications/menu"

app_dirs() {
  local dir IFS=:
  printf '%s\n' "${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  # Rinzai's own builds (e.g. Terminology) live here; prefer them.
  printf '%s\n' "${SYSTEM_PREFIX:-/opt/enlightenment}/share/applications"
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

install_hint() {
  if command -v pacman >/dev/null; then
    echo "Install it with: sudo pacman -S --needed $1" >&2
  elif command -v apt-get >/dev/null; then
    echo "Install it with: sudo apt-get install $1" >&2
  fi
}

terminology_path="$(find_desktop_file terminology.desktop)" || {
  echo "Could not find terminology.desktop (is Terminology installed?)" >&2
  install_hint terminology
  exit 1
}
chromium_path="$(find_desktop_file chromium.desktop chromium_chromium.desktop \
  chromium-browser.desktop google-chrome.desktop)" || {
  echo "Could not find a Chromium desktop entry" >&2
  install_hint chromium
  exit 1
}
# kitty is a favorite too; install it from the distro if it is missing.
kitty_path="$(find_desktop_file kitty.desktop)" || {
  echo "kitty is not installed; installing it" >&2
  if command -v pacman >/dev/null; then
    sudo pacman -S --needed --noconfirm kitty
  elif command -v apt-get >/dev/null; then
    sudo env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 install -y kitty
  else
    echo "Unsupported package manager (expected apt-get or pacman); install kitty manually." >&2
    exit 1
  fi
  kitty_path="$(find_desktop_file kitty.desktop)" || {
    echo "Could not find kitty.desktop after installing kitty" >&2
    exit 1
  }
}
terminology_id="$(basename "$terminology_path")"
kitty_id="$(basename "$kitty_path")"
chromium_id="$(basename "$chromium_path")"

extra_app_dirs=""
for dir in "$(dirname "$terminology_path")" "$(dirname "$kitty_path")" "$(dirname "$chromium_path")"; do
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
    <Filename>$kitty_id</Filename>
    <Filename>$chromium_id</Filename>
  </Include>
</Menu>
EOF
  mv -f "$tmp" "$dir/$file"
  trap - RETURN
}

write_menu "$menu_dir" favorite.menu Favorites
write_menu "${XDG_CONFIG_HOME:-$HOME/.config}/menus" applications.menu Applications

# ---------------------------------------------------------------- ibar launchers
# Drop Firefox from the shelf's IBar (the launcher icons between the pager and
# the mixer). Each IBar source lists its icons in bar/<source>/.order, which
# Enlightenment watches, so the icon goes away without logging in again.
remove_ibar_launcher() {
  local order tmp
  for order in "$HOME"/.e/e/applications/bar/*/.order; do
    [[ -f "$order" ]] || continue
    grep -qxF "$1" "$order" || continue
    tmp="$(mktemp "$(dirname "$order")/.order.XXXXXX")"
    grep -vxF "$1" "$order" >"$tmp" || true
    chmod --reference="$order" "$tmp"
    mv -f "$tmp" "$order"
  done
}
remove_ibar_launcher firefox.desktop

# ---------------------------------------------------------------- desktop clock
# A large analog clock from Enlightenment's own clock module, placed on the
# desktop (gadman's background layer) in the top-right corner. Enlightenment
# reads e.cfg at startup and writes it back when settings change, so this
# edits the profile's config files; log in again to see the clock. Rerunning
# sit.sh is safe and restores the clock if it was removed.
# CLOCK_SECONDS=1 shows the red second hand.
CLOCK_ID="clock.desk"
e_prefix="${SYSTEM_PREFIX:-/opt/enlightenment}"

eet_tool() {
  if [[ -x "$e_prefix/bin/eet" ]]; then
    LD_LIBRARY_PATH="$e_prefix/lib/x86_64-linux-gnu:$e_prefix/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$e_prefix/bin/eet" "$@"
  else
    eet "$@"
  fi
}

# recode FILE AWK_PROGRAM: decode FILE's "config" key, filter it through awk
# and write it back atomically when awk changed something.
recode() {
  local cfg="$1" prog="$2" dir tmp_in tmp_out tmp_cfg
  dir="$(dirname "$cfg")"
  tmp_in="$(mktemp)"; tmp_out="$(mktemp)"; tmp_cfg="$(mktemp "$dir/.$(basename "$cfg").XXXXXX")"
  eet_tool -d "$cfg" config "$tmp_in" >/dev/null
  awk -v id="$CLOCK_ID" -v secs="$clock_seconds" "$prog" "$tmp_in" >"$tmp_out"
  if ! cmp -s "$tmp_in" "$tmp_out"; then
    cp -p "$cfg" "$tmp_cfg"
    eet_tool -e "$tmp_cfg" config "$tmp_out" 1 >/dev/null
    mv -f "$tmp_cfg" "$cfg"
  fi
  rm -f "$tmp_in" "$tmp_out" "$tmp_cfg"
}

setup_clock() {
  local profile=standard cfg_dir clock_cfg
  clock_seconds="${CLOCK_SECONDS:-0}"
  command -v eet >/dev/null || [[ -x "$e_prefix/bin/eet" ]] \
    || { echo "warning: eet not found; skipping the desktop clock" >&2; return 0; }
  if [[ -f "$HOME/.e/e/config/profile.cfg" ]]; then
    profile="$(eet_tool -x "$HOME/.e/e/config/profile.cfg" config /dev/stdout 2>/dev/null | tr -d '\0')"
    [[ -n "$profile" ]] || profile=standard
  fi
  cfg_dir="$HOME/.e/e/config/$profile"
  if [[ ! -f "$cfg_dir/e.cfg" ]]; then
    local sys_dir="$e_prefix/share/enlightenment/data/config/$profile"
    [[ -f "$sys_dir/e.cfg" ]] || { echo "warning: no e.cfg for profile '$profile'; skipping the desktop clock" >&2; return 0; }
    mkdir -p "$cfg_dir"
    cp -an "$sys_dir/." "$cfg_dir/"
  fi

  # Add a "clock" client to the gadman (desktop) gadcon unless it is there.
  recode "$cfg_dir/e.cfg" '
    function client() {
      return "group \"E_Config_Gadcon_Client\" struct {\n" \
        "value \"name\" string: \"clock\";\nvalue \"id\" string: \"" id "\";\n" \
        "value \"geom.pos\" int: 0;\nvalue \"geom.size\" int: 0;\nvalue \"geom.res\" int: 800;\n" \
        "value \"geom.pos_x\" double: 0.80;\nvalue \"geom.pos_y\" double: 0.04;\n" \
        "value \"geom.size_w\" double: 0.17;\nvalue \"geom.size_h\" double: 0.272;\n" \
        "value \"state_info.seq\" int: 0;\nvalue \"state_info.flags\" int: 0;\n" \
        "value \"style\" string: \"plain\";\nvalue \"autoscroll\" uchar: 0;\nvalue \"resizable\" uchar: 1;\n}"
    }
    function flush(   i, has_list, done) {
      if (buf_n == 0) return
      if (is_gadman && !has_clock) {
        for (i = 1; i <= buf_n; i++) if (buf[i] ~ /group "clients" list \{/) has_list = 1
        for (i = 1; i <= buf_n; i++) {
          print buf[i]
          if (done) continue
          if (has_list && buf[i] ~ /group "clients" list \{/) { print client(); done = 1 }
          else if (!has_list && i == 1) { print "group \"clients\" list {"; print client(); print "}"; done = 1 }
        }
      } else for (i = 1; i <= buf_n; i++) print buf[i]
      buf_n = 0; is_gadman = 0; has_clock = 0
    }
    depth == 0 && /group "E_Config_Gadcon" struct \{/ { inside = 1 }
    inside {
      buf[++buf_n] = $0
      if ($0 ~ /value "name" string: "gadman";/) is_gadman = 1
      if ($0 ~ /value "name" string: "clock";/) has_clock = 1
      n = gsub(/\{/, "{"); m = gsub(/\}/, "}"); depth += n - m
      if (depth == 0) { inside = 0; flush() }
      next
    }
    { print }'

  # Make that clock instance analog; seconds per CLOCK_SECONDS.
  clock_cfg="$cfg_dir/module.clock.cfg"
  if [[ ! -f "$clock_cfg" ]]; then
    local seed
    seed="$(mktemp)"
    printf 'group "Config" struct {\n}\n' >"$seed"
    eet_tool -e "$clock_cfg" config "$seed" 1 >/dev/null
    rm -f "$seed"
  fi
  recode "$clock_cfg" '
    { line[++n] = $0 }
    END {
      item = "group \"Config_Item\" struct {\nvalue \"id\" string: \"" id "\";\n" \
        "value \"weekend.start\" int: 6;\nvalue \"weekend.len\" int: 2;\nvalue \"week.start\" int: 1;\n" \
        "value \"digital_clock\" int: 0;\nvalue \"digital_24h\" int: 1;\n" \
        "value \"show_seconds\" int: " secs ";\nvalue \"show_date\" int: 0;\n}"
      # Drop an existing item for our id; it is re-added with wanted values.
      for (i = 1; i <= n; i++) {
        if (line[i] ~ /group "Config_Item" struct \{/) {
          for (j = i; line[j] !~ /^[[:space:]]*\}[[:space:]]*$/; j++) ;
          mine = 0
          for (k = i; k <= j; k++) if (index(line[k], "value \"id\" string: \"" id "\";")) mine = 1
          if (mine) { for (k = i; k <= j; k++) skip[k] = 1 }
          i = j
        }
        if (line[i] ~ /group "items" list \{/) has_items = 1
      }
      for (i = 1; i <= n; i++) {
        if (skip[i]) continue
        if (!has_items && i == n) print "group \"items\" list {\n" item "\n}"
        print line[i]
        if (has_items && line[i] ~ /group "items" list \{/) print item
      }
    }'
}

setup_clock

echo "Enlightenment application menu now contains:"
echo "  $terminology_id"
echo "  $kitty_id"
echo "  $chromium_id"
echo
echo "Settings, Logout, and Shutdown remain in Enlightenment's main menu."
echo "A desktop clock (analog, top right) is configured; log in again if it is not showing."
