#!/bin/bash
# Optional resource-bounded Debian runner; the original BenchOS path is unchanged.
set -Eeuo pipefail
export LC_ALL=C.UTF-8
SCRIPT_DIR=$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")" && pwd)
HELPER="$SCRIPT_DIR/part/lite_runtime.py"
IP_TEST=yes NET_MODE=low TRACE_TEST=yes AUTO=no CHECK=no
OUTPUT_BASE=/var/log/nodequality-lite
LANGUAGE=cn

usage() {
    cat <<'EOF'
NodeQuality lite: Debian 12 x86_64, including 512 MiB RAM / 2 GiB disk VPSs.
Usage: bash NodeQuality-lite.sh [--yes] [--network low|full|none]
       [--ip yes|no] [--backroute yes|no] [--language cn|en]
       [--output-dir PATH] [--check]
Defaults: HardwareQuality off, IPQuality on, NetQuality low-data, backroute on.
Temporary dependencies are extracted, never installed. Results stay local.
--network full retains the original bulk speed tests and can consume much traffic.
EOF
}

fail() { printf 'NodeQuality lite: %s\n' "$*" >&2; exit 1; }
fetch() {
    curl --fail --location --silent --show-error --retry 2 --connect-timeout 15 \
        --max-time 180 --max-filesize 16777216 "$1" -o "$2"
}

run_stage() {
    local name=$1 kind=$2 script=$3 rc=0 stage_timeout=1800
    shift 3
    [[ $name != net_quality || $NET_MODE != full ]] || stage_timeout=5400
    printf '\nRUNNING %s\n' "$name"
    if timeout --kill-after=10 "$stage_timeout" bash "$script" -4 -f -n -p -l "$LANGUAGE" \
        -o "$NQ_OUTPUT/$name.json" "$@" > "$NQ_OUTPUT/$name.log" 2>&1; then
        if python3 "$HELPER" validate "$kind" "$NQ_OUTPUT/$name.json"; then
            printf '%s\tcompleted\t0\n' "$name" >> "$NQ_OUTPUT/stages.tsv"
            printf 'COMPLETED %s\n' "$name"
            return 0
        fi
        rc=65
    else
        rc=$?
    fi
    printf '%s\tfailed\t%s\n' "$name" "$rc" >> "$NQ_OUTPUT/stages.tsv"
    printf 'FAILED %s, exit %s; see %s.log\n' "$name" "$rc" "$name"
    return 0 # Continue independent stages; aggregate failure is returned at the end.
}

worker() {
    cd "$NQ_WORK"
    export HOME="$NQ_WORK/home" TMPDIR="$NQ_WORK/tmp" TERM=dumb
    mkdir -p "$HOME" "$TMPDIR" cache/archives/partial apt-lists/partial apt-lists/auxfiles runtime bin
    trap 'python3 "$HELPER" report "$NQ_OUTPUT" || true' EXIT
    printf 'Preparing temporary native dependencies; no BenchOS, package install, or swap.\n'
    local packages=(jq bc netcat-openbsd bind9-dnsutils mtr-tiny iperf3 stun-client imagemagick)
    local index
    for index in /var/lib/apt/lists/*; do
        [[ ! -f $index ]] || ln -s "$index" "apt-lists/${index##*/}"
    done
    apt-get --yes --download-only --no-install-recommends \
        -o Debug::NoLocking=true -o "Dir::Cache=$NQ_WORK/cache" \
        -o "Dir::Cache::archives=$NQ_WORK/cache/archives" \
        -o "Dir::State::lists=$NQ_WORK/apt-lists" \
        -o "Dir::State::extended_states=$NQ_WORK/extended_states" \
        -o APT::Sandbox::User=root install "${packages[@]}" > "$NQ_OUTPUT/dependencies.log" 2>&1
    shopt -s nullglob
    local debs=("$NQ_WORK"/cache/archives/*.deb) size=0 deb part
    for deb in "${debs[@]}"; do
        part=$(dpkg-deb -f "$deb" Installed-Size)
        size=$((size + ${part:-0}))
    done
    ((size <= 160 * 1024)) || fail 'Dependency extraction would exceed 160 MiB'
    for deb in "${debs[@]}"; do dpkg-deb -x "$deb" runtime; done
    rm -f -- "${debs[@]}"
    export PATH="$NQ_WORK/bin:$NQ_WORK/runtime/usr/bin:$NQ_WORK/runtime/bin:$NQ_WORK/runtime/usr/sbin:$NQ_WORK/runtime/sbin:/usr/sbin:/usr/bin:/sbin:/bin"
    export LD_LIBRARY_PATH="$NQ_WORK/runtime/usr/lib/x86_64-linux-gnu:$NQ_WORK/runtime/lib/x86_64-linux-gnu"
    export MAGICK_CONFIGURE_PATH="$NQ_WORK/runtime/etc/ImageMagick-6"
    export MAGICK_CODER_MODULE_PATH="$NQ_WORK/runtime/usr/lib/x86_64-linux-gnu/ImageMagick-6.9.11/modules-Q16/coders"
    export MAGICK_TEMPORARY_PATH="$TMPDIR" MAGICK_MEMORY_LIMIT=16MiB MAGICK_MAP_LIMIT=16MiB
    export MAGICK_DISK_LIMIT=16MiB MAGICK_THREAD_LIMIT=1 NQ_MAX_THREADS=2
    if [[ $NET_MODE == full ]]; then
        export NQ_PING_SAMPLES=10 NQ_WW_SAMPLES=12 NQ_TRACE_QUERIES=8 NQ_TRACE_RETRIES=10 NQ_TRACE_RETRY_DELAY=5
    else
        export NQ_PING_SAMPLES=4 NQ_WW_SAMPLES=4 NQ_TRACE_QUERIES=3 NQ_TRACE_RETRIES=2 NQ_TRACE_RETRY_DELAY=1
    fi
    for index in runtime/usr/bin/nc.openbsd runtime/bin/nc.openbsd; do
        [[ ! -e $index ]] || ln -s "$NQ_WORK/$index" bin/nc
    done
    [[ ! -e runtime/usr/bin/convert-im6.q16 ]] || ln -s "$NQ_WORK/runtime/usr/bin/convert-im6.q16" bin/convert
    if [[ -x runtime/usr/bin/mtr-packet ]]; then export MTR_PACKET="$NQ_WORK/runtime/usr/bin/mtr-packet"; fi
    if [[ -x runtime/usr/lib/mtr-packet ]]; then export MTR_PACKET="$NQ_WORK/runtime/usr/lib/mtr-packet"; fi
    for part in curl jq bc nc dig mtr iperf3 stun convert; do command -v "$part" >/dev/null || fail "Missing temporary dependency: $part"; done
    jq --version; dig -v; convert -version
    fetch https://raw.githubusercontent.com/xykt/IPQuality/625a7750e34ab10f5f70c9f806e654f6d066ad9a/ip.sh ip.raw.sh
    fetch https://raw.githubusercontent.com/xykt/NetQuality/709e7670e9b2c8be7fa6cfbfb1d606c789dd5ad9/net.sh net.raw.sh
    python3 "$HELPER" patch ip ip.raw.sh ip.sh
    python3 "$HELPER" patch net net.raw.sh net.sh
    if [[ $NET_MODE != none || $TRACE_TEST == yes ]]; then
        fetch https://github.com/nxtrace/NTrace-core/releases/download/v1.7.6/nexttrace_linux_amd64 bin/nexttrace
        printf '%s  %s\n' 3868c8190c961b534b8f2d0ed528796fc48d46a818ee5268fe2dfc6aa44b3a5e bin/nexttrace | sha256sum --check
        chmod 700 bin/nexttrace
        mv bin/nexttrace bin/nexttrace.real
        printf '#!/bin/bash\nexec "%s" --traceroute -M "$@"\n' "$NQ_WORK/bin/nexttrace.real" > bin/nexttrace
        chmod 700 bin/nexttrace
    fi
    if [[ $NET_MODE == full ]]; then
        fetch https://raw.githubusercontent.com/xykt/NetQuality/709e7670e9b2c8be7fa6cfbfb1d606c789dd5ad9/ref/speedtest/speedtest-x86_64 bin/speedtest
        printf '%s  %s\n' 31f1124c5ab8acdae6b9fe1741e704df420f9f2e7d429679fabe62075453c051 bin/speedtest | sha256sum --check
        chmod 700 bin/speedtest
    fi
    [[ $IP_TEST != yes ]] || run_stage ip_quality ip "$NQ_WORK/ip.sh"
    if [[ $NET_MODE == low ]]; then
        run_stage net_quality net "$NQ_WORK/net.sh" -L
    elif [[ $NET_MODE == full ]]; then
        run_stage net_quality net "$NQ_WORK/net.sh"
    fi
    [[ $TRACE_TEST != yes ]] || run_stage backroute_trace net "$NQ_WORK/net.sh" -R -S 123
    ! grep -q $'\tfailed\t' "$NQ_OUTPUT/stages.tsv"
}

if [[ ${NQ_LITE_WORKER:-0} == 1 ]]; then worker; exit; fi
while (($#)); do
    case $1 in
        --yes) AUTO=yes; shift ;;
        --check) CHECK=yes; AUTO=yes; shift ;;
        --help|-h) usage; exit 0 ;;
        --network|--ip|--backroute|--language|--output-dir)
            (($# >= 2)) || fail "Missing value for $1"
            case $1 in
                --network) NET_MODE=$2 ;; --ip) IP_TEST=$2 ;; --backroute) TRACE_TEST=$2 ;;
                --language) LANGUAGE=$2 ;; --output-dir) OUTPUT_BASE=$2 ;;
            esac
            shift 2 ;;
        *) fail "Unsupported argument: $1" ;;
    esac
done
[[ $NET_MODE =~ ^(low|full|none)$ ]] || fail 'Network mode must be low, full, or none'
[[ $IP_TEST =~ ^(yes|no)$ && $TRACE_TEST =~ ^(yes|no)$ ]] || fail 'Test selections must be yes or no'
[[ $LANGUAGE =~ ^(cn|en)$ ]] || fail 'Language must be cn or en'
[[ $OUTPUT_BASE == /* && $OUTPUT_BASE != / && $OUTPUT_BASE != *[$'\n\t ']* ]] || fail 'Use an absolute output directory without whitespace'
[[ -f $HELPER ]] || fail 'Keep part/lite_runtime.py beside this script'
if [[ $AUTO == no ]]; then
    printf 'HardwareQuality: n (disabled in the low-resource profile)\n'
    read -r -p '运行 IPQuality 测试？[y/n，默认 y]：' choice
    case ${choice:-y} in y|Y) IP_TEST=yes ;; n|N) IP_TEST=no ;; *) fail 'Invalid IP test selection' ;; esac
    read -r -p '运行 NetQuality 测试？[y/l/n，默认 l]：' choice
    case ${choice:-l} in y|Y) NET_MODE=full ;; l|L) NET_MODE=low ;; n|N) NET_MODE=none ;; *) fail 'Invalid network selection' ;; esac
    read -r -p '运行 回程路由追踪测试？[y/n，默认 y]：' choice
    case ${choice:-y} in y|Y) TRACE_TEST=yes ;; n|N) TRACE_TEST=no ;; *) fail 'Invalid backroute selection' ;; esac
fi
[[ $IP_TEST == yes || $NET_MODE != none || $TRACE_TEST == yes ]] || fail 'No tests selected'
python3 "$HELPER" check
printf 'Hardware=n IP=%s Network=%s Backroute=%s; IPv4; local results\n' "$IP_TEST" "$NET_MODE" "$TRACE_TEST"
[[ $CHECK != yes ]] || exit 0
((EUID == 0)) || fail 'Run as root to start the constrained systemd worker'
[[ $(uname -m) == x86_64 ]] || fail 'This initial lite profile supports x86_64 only'
# shellcheck source=/dev/null
. /etc/os-release
[[ ${ID:-} == debian && ${VERSION_ID:-} == 12 ]] || fail 'This dependency profile currently supports Debian 12 only'
for tool in systemd-run systemctl flock apt-get dpkg-deb curl python3; do command -v "$tool" >/dev/null || fail "Missing prerequisite: $tool"; done
exec 9>/run/lock/nodequality-lite.lock
flock -n 9 || fail 'Another NodeQuality lite test is running'
umask 077
mkdir -p -- "$OUTPUT_BASE"
NQ_OUTPUT=$(mktemp -d "$OUTPUT_BASE/run-$(date -u +%Y%m%dT%H%M%SZ).XXXXXX")
NQ_WORK=$(mktemp -d /var/tmp/nodequality-lite.XXXXXX)
touch "$NQ_WORK/.nodequality-lite-owned" "$NQ_OUTPUT/stages.tsv"
mkdir "$NQ_WORK/part"
cp -- "${BASH_SOURCE[0]}" "$NQ_WORK/NodeQuality-lite.sh"
cp -- "$HELPER" "$NQ_WORK/part/lite_runtime.py"
unit="nodequality-lite-$(date +%s)-$$"
watchdog=''
finish() {
    local rc=$?
    trap - EXIT INT TERM HUP
    [[ -z $watchdog ]] || { kill "$watchdog" 2>/dev/null || true; wait "$watchdog" 2>/dev/null || true; }
    systemctl stop "$unit.service" 2>/dev/null || true
    printf '%s\n' "$rc" > "$NQ_OUTPUT/exit-status.txt"
    if ((rc != 0)); then journalctl -u "$unit.service" --no-pager -n 30 > "$NQ_OUTPUT/sandbox.log"; fi
    [[ -f $NQ_OUTPUT/report.html ]] || python3 "$HELPER" report "$NQ_OUTPUT" || true
    python3 "$HELPER" cleanup "$NQ_WORK" || rc=1
    printf 'Results: %s/report.html\n' "$NQ_OUTPUT"
    exit "$rc"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
watch_disk() {
    while sleep 2; do
        free=$(df -Pk /var/tmp | awk 'NR==2 {print $4}')
        used=$(du -sk "$NQ_WORK" 2>/dev/null | awk '{print $1}')
        if ((free < 256 * 1024 || ${used:-0} > 192 * 1024)); then
            printf 'Disk guard stopped the test; system reserve protected.\n' > "$NQ_OUTPUT/disk-guard.txt"
            systemctl stop "$unit.service" || true
            return
        fi
    done
}
watch_disk & watchdog=$!
export NQ_OUTPUT NQ_WORK IP_TEST NET_MODE TRACE_TEST LANGUAGE
max_runtime=45min
[[ $NET_MODE != full ]] || max_runtime=2h
systemd-run --quiet --wait --pipe --collect --unit="$unit" \
    --property=MemoryHigh=160M --property=MemoryMax=224M --property=MemorySwapMax=0 \
    --property=CPUQuota=70% --property=Nice=10 --property=TasksMax=128 \
    --property="RuntimeMaxSec=$max_runtime" --property=TimeoutStopSec=15s --property=LimitFSIZE=48M \
    --property=NoNewPrivileges=yes --property=ProtectSystem=strict --property=ProtectHome=yes \
    --property=PrivateTmp=yes --property=ProtectKernelTunables=yes --property=ProtectKernelModules=yes \
    --property=ProtectControlGroups=yes --property='InaccessiblePaths=-/usr/local/etc/shadowsocks-rust -/var/backups' \
    --property="BindPaths=$NQ_WORK" --property="ReadWritePaths=$NQ_WORK $NQ_OUTPUT" \
    --setenv=NQ_LITE_WORKER=1 --setenv="NQ_OUTPUT=$NQ_OUTPUT" --setenv="NQ_WORK=$NQ_WORK" \
    --setenv="IP_TEST=$IP_TEST" --setenv="NET_MODE=$NET_MODE" --setenv="TRACE_TEST=$TRACE_TEST" \
    --setenv="LANGUAGE=$LANGUAGE" /bin/bash "$NQ_WORK/NodeQuality-lite.sh" \
    2>&1 | tee "$NQ_OUTPUT/runner.log"
[[ ! -f $NQ_OUTPUT/disk-guard.txt ]] || exit 1
