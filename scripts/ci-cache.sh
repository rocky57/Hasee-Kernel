#!/usr/bin/env bash
# Sourced only inside the disposable x86_64 build container, as builder.
# Explicit compiler wrappers; do not cache source trees, final linked kernels,
# modules, Rust output or weaken compiler/header/hash checks.
setup_ccache() {
  local work=${1:-/work} cache=${2:-/cache/ccache} real compiler found=0
  real=$(command -v ccache) || return 1
  mkdir -p "$work/ccache-wrappers" "$work/ccache-tmp" "$cache" || return 1
  # Never read arbitrary configuration restored with a public cache.
  : > "$work/ccache.conf" || return 1
  export CCACHE_CONFIGPATH="$work/ccache.conf" CCACHE_DIR="$cache"
  export CCACHE_TEMPDIR="$work/ccache-tmp" CCACHE_MAXSIZE=4G CCACHE_COMPILERCHECK=content
  export CCACHE_PATH=/usr/bin
  for compiler in gcc g++ cc c++ clang clang++; do
    if [[ -x /usr/bin/$compiler ]]; then
      ln -sfn "$real" "$work/ccache-wrappers/$compiler" || return 1
      found=1
    fi
  done
  (( found )) || return 1
  # If ccache cannot initialize (including a corrupt restored directory),
  # don't prepend wrappers; normal compilation can still continue.
  "$real" --zero-stats || return 1
  export PATH="$work/ccache-wrappers:$PATH"
  export HASEE_CCACHE_ACTIVE=1
  printf 'ccache enabled: %s\n' "$cache"
  printf 'compiler wrappers: gcc=%s clang=%s\n' "$(command -v gcc || true)" "$(command -v clang || true)"
}

report_ccache() {
  local report=$1
  if [[ ${HASEE_CCACHE_ACTIVE:-0} == 1 ]]; then
    ccache --show-stats > "$report/ccache-stats.txt" 2>&1 || true
    ccache --print-stats > "$report/ccache-counters.txt" 2>&1 || true
    cat "$report/ccache-stats.txt" || true
    # Machine readable counters: do not advertise savings if no compilation
    # was cacheable (for example an upstream recipe using absolute CC paths).
    awk '$1=="direct_cache_hit"||$1=="preprocessed_cache_hit"{h+=$2} $1=="cache_miss"{m+=$2} END{if(h+m>0)printf "cacheable=%d hits=%d misses=%d hit_rate=%.1f%%\n",h+m,h,m,100*h/(h+m);else print "WARNING: no cacheable compiler calls detected (or counters unavailable)"}' "$report/ccache-counters.txt" | tee "$report/ccache-summary.txt" || true
  else
    echo 'ccache not active; ordinary build' > "$report/ccache-summary.txt"
  fi
}
