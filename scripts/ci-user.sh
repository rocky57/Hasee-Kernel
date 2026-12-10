#!/usr/bin/env bash
# Reuse the image's unprivileged builder account if it already exists.
ensure_builder_user() {
  if ! getent passwd builder >/dev/null; then
    if getent group builder >/dev/null; then
      useradd -m -g builder -s /bin/bash builder
    else
      useradd -m -U -s /bin/bash builder
    fi
  fi
  local entry uid
  entry=$(getent passwd builder) || return 1
  IFS=: read -r _ _ uid _ _ BUILDER_HOME _ <<< "$entry"
  [[ $uid =~ ^[0-9]+$ && $uid != 0 && $(id -u builder) != 0 ]] || { echo 'Unsafe builder UID' >&2; return 1; }
  BUILDER_GROUP=$(id -gn builder) || return 1
  [[ $BUILDER_HOME == /* && $BUILDER_HOME != / && $BUILDER_HOME != /root && -n $BUILDER_GROUP ]] || { echo 'Invalid builder account' >&2; return 1; }
  if [[ ! -d $BUILDER_HOME ]]; then
    install -d -m 0700 -o builder -g "$BUILDER_GROUP" "$BUILDER_HOME"
  fi
  runuser -u builder -- test -w "$BUILDER_HOME" || { echo 'Builder home is not writable' >&2; return 1; }
  printf 'CI builder: uid=%s group=%s home=%s\n' "$uid" "$BUILDER_GROUP" "$BUILDER_HOME"
}
