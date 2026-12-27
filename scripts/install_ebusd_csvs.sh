#!/usr/bin/env sh
# ==============================================================================
# aroTHERM & GeniaAir (eBUS) — eBUSd CSV Installer & Updater
# ==============================================================================
# Installs (first-time setup) or updates the bundled eBUSd CSV configuration
# files from https://github.com/R91g/arotherm-genia-ebusd without touching any
# unrelated user CSVs.
#
# Quick usage (latest stable release, auto-detect destination):
#   curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh
#
# Options (pass via `sh -s -- <options>` when piping from curl):
#   -d, --dir <PATH>        Target eBUSd config root (where broadcast.csv and vaillant/ live)
#   -v, --version <TAG>     Download from a specific tag/ref (e.g. v1.3.2)
#       --ref <REF>         Alias for --version
#       --main              Download from the 'main' branch (unreleased fixes)
#       --no-backup         Do not back up modified files before overwriting
#       --dry-run           Download & validate only; do not modify target files
#       --reload            Send 'reload' to eBUSd over TCP after changes
#       --ebusd-host <HOST> eBUSd TCP host for --reload (default: auto-detect)
#       --ebusd-port <PORT> eBUSd TCP port for --reload (default: 8888)
#   -h, --help              Show this help message
# ==============================================================================

set -eu

REPO="R91g/arotherm-genia-ebusd"
RAW_BASE="https://raw.githubusercontent.com/${REPO}"
API_LATEST="https://api.github.com/repos/${REPO}/releases/latest"

# Exact list of CSV files shipped in ebusd-configuration/
CSV_FILES="
broadcast.csv
vaillant/04.netx3.csv
vaillant/08.hmu.csv
vaillant/08.hmu.HW5103.csv
vaillant/08.hmux0.csv
vaillant/15.700.csv
vaillant/15.720.csv
vaillant/15.b7s.csv
vaillant/15.bass2.csv
vaillant/15.bass3.csv
vaillant/15.basv2.csv
vaillant/15.basv3.csv
vaillant/15.ctls2.csv
vaillant/15.ctls3.csv
vaillant/15.ctlv2.csv
vaillant/15.ctlv3.csv
vaillant/26.vr_71.csv
vaillant/52.vr_70.csv
vaillant/76.vwz.csv
vaillant/76.vwzio.csv
vaillant/76.vwzio.HW0504.csv
vaillant/a2.big00.csv
vaillant/f6.netx2.csv
vaillant/f6.netx3.csv
"

TARGET_DIR=""
GIT_REF=""
USE_MAIN=0
DO_BACKUP=1
DRY_RUN=0
DO_RELOAD=0
EBUSD_HOST=""
EBUSD_PORT=8888
DETECTED_ENV="custom"
DETECTED_ADDON_SLUG=""

print_help() {
    cat <<'EOF'
aroTHERM & GeniaAir (eBUS) — eBUSd CSV Installer & Updater

Usage:
  install_ebusd_csvs.sh [OPTIONS]
  curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh -s -- [OPTIONS]

Options:
  -d, --dir <PATH>        Target eBUSd config directory (contains broadcast.csv & vaillant/)
  -v, --version <TAG>     Install CSVs from a specific release tag (e.g. v1.3.2)
      --ref <REF>         Install CSVs from a specific branch, tag, or commit SHA
      --main              Install latest CSVs from the 'main' branch
      --no-backup         Skip creating a timestamped backup of modified files
      --dry-run           Download and compare without writing to the target directory
      --reload            Trigger eBUSd TCP 'reload' after installing/updating files
      --ebusd-host <HOST> eBUSd TCP host for --reload (default: auto-detect)
      --ebusd-port <PORT> eBUSd TCP port for --reload (default: 8888)
  -h, --help              Show this help and exit

Examples:
  # Install or update using the latest stable release (auto-detects HAOS add-on or /etc/ebusd):
  curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh

  # Install into a custom Docker volume directory:
  curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh -s -- -d /srv/ebusd/en

  # Pull unreleased CSV fixes from main (dry run first):
  curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh -s -- --main --dry-run
EOF
}

log() {
    printf '%s\n' "$*"
}

err() {
    printf 'ERROR: %s\n' "$*" >&2
}

# Parse CLI arguments
while [ $# -gt 0 ]; do
    case "$1" in
        -d|--dir)
            [ $# -ge 2 ] || { err "Missing argument for $1"; exit 1; }
            TARGET_DIR="$2"
            shift 2
            ;;
        -v|--version|--ref)
            [ $# -ge 2 ] || { err "Missing argument for $1"; exit 1; }
            GIT_REF="$2"
            shift 2
            ;;
        --main)
            USE_MAIN=1
            shift
            ;;
        --no-backup)
            DO_BACKUP=0
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --reload)
            DO_RELOAD=1
            shift
            ;;
        --ebusd-host)
            [ $# -ge 2 ] || { err "Missing argument for $1"; exit 1; }
            EBUSD_HOST="$2"
            shift 2
            ;;
        --ebusd-port)
            [ $# -ge 2 ] || { err "Missing argument for $1"; exit 1; }
            EBUSD_PORT="$2"
            shift 2
            ;;
        -h|--help)
            print_help
            exit 0
            ;;
        *)
            err "Unknown option: $1 (use --help for usage)"
            exit 1
            ;;
    esac
done

# Pick HTTP client (curl preferred, wget fallback)
if command -v curl >/dev/null 2>&1; then
    HTTP_TOOL="curl"
elif command -v wget >/dev/null 2>&1; then
    HTTP_TOOL="wget"
else
    err "Neither 'curl' nor 'wget' was found. Please install one and retry."
    exit 1
fi

http_get_stdout() {
    if [ "$HTTP_TOOL" = "curl" ]; then
        curl -fsSL "$1"
    else
        wget -qO- "$1"
    fi
}

LAST_HTTP_CODE=""

http_download_status() {
    url="$1"
    dest="$2"
    attempt=1
    max_attempts=3
    LAST_HTTP_CODE=""

    while [ "$attempt" -le "$max_attempts" ]; do
        rm -f "$dest"
        if [ "$HTTP_TOOL" = "curl" ]; then
            rc=0
            http_code=$(curl -sSL --connect-timeout 10 --max-time 30 -o "$dest" -w "%{http_code}" "$url" 2>/dev/null) || rc=$?
            LAST_HTTP_CODE="${http_code:-000}"
            if [ "$rc" -eq 0 ] && [ "$LAST_HTTP_CODE" = "200" ]; then
                return 0
            fi
            rm -f "$dest"
            if [ "$LAST_HTTP_CODE" = "404" ]; then
                return 2
            fi
        else
            hdr_file="${dest}.hdr"
            rm -f "$hdr_file"
            rc=0
            wget -S -T 30 -O "$dest" "$url" 2>"$hdr_file" || rc=$?
            http_code=$(awk '/^  *HTTP\/[0-9.]+ [0-9][0-9][0-9]/ { code = $2 } END { print code }' "$hdr_file" 2>/dev/null || true)
            rm -f "$hdr_file"
            LAST_HTTP_CODE="${http_code:-000}"
            if [ "$rc" -eq 0 ] && { [ "$LAST_HTTP_CODE" = "200" ] || [ "$LAST_HTTP_CODE" = "000" ]; }; then
                LAST_HTTP_CODE="200"
                return 0
            fi
            rm -f "$dest"
            if [ "$LAST_HTTP_CODE" = "404" ]; then
                return 2
            fi
        fi

        if [ "$attempt" -lt "$max_attempts" ]; then
            sleep "${CSV_INSTALLER_RETRY_DELAY:-1}"
        fi
        attempt=$((attempt + 1))
    done

    return 1
}

# Resolve target directory
detect_target_dir() {
    if [ -n "$TARGET_DIR" ]; then
        DETECTED_ENV="custom"
        return 0
    fi

    # 1. Home Assistant eBUSd App/Add-on (/app_configs on HA 2026+ Terminal & SSH,
    #    /addon_configs on older HA / Advanced SSH & Web Terminal).
    #    Prefer standard LukasGrebe slug first, then any *_ebusd directory.
    for configs_root in /app_configs /addon_configs; do
        if [ -d "${configs_root}/b4d7ad18_ebusd" ]; then
            DETECTED_ENV="ha_addon"
            DETECTED_ADDON_SLUG="b4d7ad18_ebusd"
            TARGET_DIR="${configs_root}/b4d7ad18_ebusd/ebusd-configuration/en"
            return 0
        fi
    done

    for configs_root in /app_configs /addon_configs; do
        for addon_dir in "${configs_root}"/*_ebusd; do
            if [ -d "$addon_dir" ]; then
                DETECTED_ENV="ha_addon"
                DETECTED_ADDON_SLUG=$(basename "$addon_dir")
                TARGET_DIR="${addon_dir}/ebusd-configuration/en"
                return 0
            fi
        done
    done

    # 2. Home Assistant shared folder (/share/ebusd-configuration — accessible from both HA Core shell_command and eBUSd add-on)
    if [ -d "/share/ebusd-configuration" ]; then
        DETECTED_ENV="ha_share"
        DETECTED_ADDON_SLUG=""
        TARGET_DIR="/share/ebusd-configuration/en"
        return 0
    fi

    # 3. Standalone Linux / Docker host (/etc/ebusd)
    if [ -d "/etc/ebusd" ]; then
        DETECTED_ENV="linux"
        TARGET_DIR="/etc/ebusd/en"
        return 0
    fi

    err "Could not auto-detect an eBUSd configuration directory."
    err "Checked: /app_configs/*_ebusd, /addon_configs/*_ebusd, /share/ebusd-configuration, and /etc/ebusd."
    err "Please specify your directory explicitly with: -d /path/to/ebusd-configuration/en"
    exit 1
}

# Validate and normalize git ref (rejects traversal/query/whitespace; adds 'v' to bare SemVer)
validate_git_ref() {
    ref="$1"
    if [ -z "$ref" ]; then
        err "Git reference must not be empty."
        exit 1
    fi
    case "$ref" in
        *..*|*//*|/*|*/|*'?'*|*'#'*|*'%'*|*':'*|*'\'*|*' '*|*"	"*)
            err "Invalid git ref '${ref}': path traversal, query, or whitespace characters are not allowed."
            exit 1
            ;;
    esac
    if ! printf '%s' "$ref" | grep -Eq '^[A-Za-z0-9._/-]{1,128}$'; then
        err "Invalid git ref '${ref}': allowed characters are [A-Za-z0-9._/-] (max 128 chars)."
        exit 1
    fi
}

normalize_git_ref() {
    ref="$1"
    if printf '%s' "$ref" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$'; then
        printf 'v%s' "$ref"
    else
        printf '%s' "$ref"
    fi
}

# Reject symbolic links before writing/replacing files in target or backup directories
reject_symlink() {
    if [ -L "$1" ]; then
        err "Refusing to write through symbolic link: $1"
        exit 1
    fi
}

# Atomically install a staged file to dst inside the same directory without following symlinks
install_file_atomic() {
    src="$1"
    dst="$2"
    reject_symlink "$dst"
    tmp_dst="${dst}.tmp.$$"
    reject_symlink "$tmp_dst"
    rm -f "$tmp_dst"
    cp "$src" "$tmp_dst"
    mv -f "$tmp_dst" "$dst"
}

# Resolve git ref (latest stable release by default; fail closed if GitHub API is unreachable)
resolve_git_ref() {
    if [ -n "$GIT_REF" ]; then
        GIT_REF=$(normalize_git_ref "$GIT_REF")
        validate_git_ref "$GIT_REF"
        return 0
    fi
    if [ "$USE_MAIN" -eq 1 ]; then
        GIT_REF="main"
        return 0
    fi

    latest_tag=""
    if api_json=$(http_get_stdout "$API_LATEST" 2>/dev/null); then
        latest_tag=$(printf '%s\n' "$api_json" | sed -n 's/.*"tag_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1)
    fi

    if [ -n "$latest_tag" ]; then
        GIT_REF=$(normalize_git_ref "$latest_tag")
        validate_git_ref "$GIT_REF"
    else
        err "Could not resolve latest stable release from GitHub API (${API_LATEST})."
        err "Refusing to silently fall back to 'main'. Retry later, or pass -v <tag> (e.g. -v v1.5.0) or --main explicitly."
        exit 1
    fi
}

# Basic sanity validation so an HTML error page never overwrites a real CSV
validate_csv() {
    file_path="$1"
    if [ ! -s "$file_path" ]; then
        return 1
    fi
    first_line=$(head -n 1 "$file_path")
    case "$first_line" in
        *'<html'*|*'<HTML'*|*'<!DOCTYPE'*|*'<!doctype'*)
            return 1
            ;;
    esac
    if grep -q '^type,circuit,' "$file_path"; then
        return 0
    fi
    return 1
}

detect_target_dir
resolve_git_ref

IS_FRESH_INSTALL=0
if [ ! -f "${TARGET_DIR}/broadcast.csv" ] && [ ! -d "${TARGET_DIR}/vaillant" ]; then
    IS_FRESH_INSTALL=1
fi

log "========================================================================"
log " aroTHERM & GeniaAir (eBUS) — eBUSd CSV Installer / Updater"
log "========================================================================"
log " Source ref : ${REPO} @ ${GIT_REF}"
log " Target dir : ${TARGET_DIR}"
if [ "$IS_FRESH_INSTALL" -eq 1 ]; then
    log " Mode       : Fresh installation"
else
    log " Mode       : Update existing configuration"
fi
if [ "$DRY_RUN" -eq 1 ]; then
    log " Dry run    : YES (no files will be modified)"
fi
log ""

# Stage all downloads into a temporary directory first (atomic)
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT INT TERM

# Historical tag compatibility: allow skipping ONLY on a confirmed HTTP 404
# when the requested ref predates the introduction of that specific CSV file.
# On main, feature branches, and v1.6.0-beta.3+, ALL 24 CSVs are mandatory.
can_skip_missing_csv() {
    rel_file="$1"
    ref_name="$2"
    case "$ref_name" in
        v1.0.*|v1.1.*|v1.2.*|v1.3.*|v1.4.*|v1.5.0-beta.1)
            case "$rel_file" in
                vaillant/15.700.csv|vaillant/15.720.csv|vaillant/15.b7s.csv|vaillant/15.bass2.csv|vaillant/15.basv2.csv|vaillant/15.ctls2.csv|vaillant/15.ctls3.csv|vaillant/26.vr_71.csv|vaillant/52.vr_70.csv|vaillant/76.vwz.csv|vaillant/76.vwzio.HW0504.csv|vaillant/a2.big00.csv|vaillant/f6.netx2.csv) return 0 ;;
                *) return 1 ;;
            esac
            ;;
        v1.5.0-beta.2|v1.5.0-beta.3|v1.5.0-beta.4)
            case "$rel_file" in
                vaillant/15.700.csv|vaillant/15.b7s.csv|vaillant/76.vwz.csv|vaillant/a2.big00.csv) return 0 ;;
                *) return 1 ;;
            esac
            ;;
        v1.5.*)
            case "$rel_file" in
                vaillant/15.700.csv|vaillant/15.b7s.csv|vaillant/a2.big00.csv) return 0 ;;
                *) return 1 ;;
            esac
            ;;
        v1.6.0-beta.1|v1.6.0-beta.2)
            case "$rel_file" in
                vaillant/15.b7s.csv|vaillant/a2.big00.csv) return 0 ;;
                *) return 1 ;;
            esac
            ;;
        *)
            return 1
            ;;
    esac
}

log "Downloading and validating CSV files..."
mkdir -p "${TMP_DIR}/vaillant"
DOWNLOADED_FILES=""
SKIPPED=0
for rel in $CSV_FILES; do
    url="${RAW_BASE}/${GIT_REF}/ebusd-configuration/${rel}"
    staged="${TMP_DIR}/${rel}"
    dl_rc=0
    http_download_status "$url" "$staged" || dl_rc=$?
    if [ "$dl_rc" -ne 0 ]; then
        rm -f "$staged"
        if [ "$dl_rc" -eq 2 ] && can_skip_missing_csv "$rel" "$GIT_REF"; then
            SKIPPED=$((SKIPPED + 1))
            log "  [skipped]   ${rel} (HTTP 404; not present in legacy ref ${GIT_REF})"
            continue
        fi
        if [ "$dl_rc" -eq 2 ]; then
            err "Failed to download ${url} (HTTP 404: expected file missing in ${GIT_REF})"
        elif [ -n "$LAST_HTTP_CODE" ] && [ "$LAST_HTTP_CODE" != "000" ]; then
            err "Failed to download ${url} (HTTP ${LAST_HTTP_CODE} after retries)"
        else
            err "Failed to download ${url} (network error or timeout after retries)"
        fi
        err "Aborted without modifying any files in ${TARGET_DIR}."
        exit 1
    fi
    if ! validate_csv "$staged"; then
        err "Downloaded file '${rel}' failed CSV validation."
        err "Aborted without modifying any files in ${TARGET_DIR}."
        exit 1
    fi
    DOWNLOADED_FILES="${DOWNLOADED_FILES} ${rel}"
done
log "All CSV files downloaded and verified."
log ""

INSTALLED=0
UPDATED=0
UNCHANGED=0
BACKUP_DIR=""
TIMESTAMP=$(date +%Y%m%d_%H%M%S)

if [ "$DRY_RUN" -eq 0 ]; then
    reject_symlink "$TARGET_DIR"
    reject_symlink "${TARGET_DIR}/vaillant"
    mkdir -p "${TARGET_DIR}/vaillant"
    reject_symlink "${TARGET_DIR}/vaillant"
fi

for rel in $DOWNLOADED_FILES; do
    staged="${TMP_DIR}/${rel}"
    dest="${TARGET_DIR}/${rel}"

    if [ "$DRY_RUN" -eq 0 ]; then
        reject_symlink "$dest"
    fi

    if [ -f "$dest" ] && [ ! -L "$dest" ]; then
        if cmp -s "$staged" "$dest"; then
            UNCHANGED=$((UNCHANGED + 1))
            log "  [unchanged] ${rel}"
        else
            UPDATED=$((UPDATED + 1))
            if [ "$DRY_RUN" -eq 1 ]; then
                log "  [would update] ${rel}"
            else
                if [ "$DO_BACKUP" -eq 1 ]; then
                    if [ -z "$BACKUP_DIR" ]; then
                        BACKUP_DIR="${TARGET_DIR}/.backup_${TIMESTAMP}"
                    fi
                    reject_symlink "$BACKUP_DIR"
                    backup_parent=$(dirname "${BACKUP_DIR}/${rel}")
                    reject_symlink "$backup_parent"
                    mkdir -p "$backup_parent"
                    reject_symlink "${BACKUP_DIR}/${rel}"
                    cp -p "$dest" "${BACKUP_DIR}/${rel}"
                fi
                install_file_atomic "$staged" "$dest"
                log "  [updated]   ${rel}"
            fi
        fi
    else
        INSTALLED=$((INSTALLED + 1))
        if [ "$DRY_RUN" -eq 1 ]; then
            log "  [would install] ${rel}"
        else
            install_file_atomic "$staged" "$dest"
            log "  [installed] ${rel}"
        fi
    fi
done

log ""
log "Summary: ${INSTALLED} installed, ${UPDATED} updated, ${UNCHANGED} unchanged."
if [ -n "$BACKUP_DIR" ]; then
    log "Backup : ${BACKUP_DIR}"
fi

# Optional live TCP reload
RELOAD_CANDIDATES=""
add_reload_candidate() {
    cand="$1"
    [ -n "$cand" ] || return 0
    case " $RELOAD_CANDIDATES " in
        *" $cand "*) return 0 ;;
    esac
    if [ -z "$RELOAD_CANDIDATES" ]; then
        RELOAD_CANDIDATES="$cand"
    else
        RELOAD_CANDIDATES="${RELOAD_CANDIDATES} ${cand}"
    fi
}

discover_supervisor_ebusd_hosts() {
    [ -n "${SUPERVISOR_TOKEN:-}" ] || return 0
    addons_json=""
    if [ "$HTTP_TOOL" = "curl" ]; then
        addons_json=$(curl -fsS --max-time 2 \
            -H "Authorization: Bearer ${SUPERVISOR_TOKEN}" \
            "http://supervisor/addons" 2>/dev/null) || return 0
    else
        addons_json=$(wget -qO- -T 2 \
            --header="Authorization: Bearer ${SUPERVISOR_TOKEN}" \
            "http://supervisor/addons" 2>/dev/null) || return 0
    fi
    # Extract any installed add-on slug containing 'ebusd' (POSIX sh / BusyBox safe)
    sup_slugs=$(printf '%s' "$addons_json" \
        | tr '{},' '\n\n\n' \
        | sed -n 's/.*"slug"[[:space:]]*:[[:space:]]*"\([^"]*[eE][bB][uU][sS][dD][^"]*\)".*/\1/p') || return 0
    for sup_slug in $sup_slugs; do
        add_reload_candidate "$(printf '%s' "$sup_slug" | tr '_' '-')"
    done
}

RELOAD_OK=0
if [ "$DO_RELOAD" -eq 1 ] && [ "$DRY_RUN" -eq 0 ]; then
    if [ $((INSTALLED + UPDATED)) -eq 0 ]; then
        log "No CSV changes detected; skipping eBUSd reload."
    else
        if [ -n "$EBUSD_HOST" ]; then
            add_reload_candidate "$EBUSD_HOST"
        else
            if [ -n "$DETECTED_ADDON_SLUG" ]; then
                add_reload_candidate "$(printf '%s' "$DETECTED_ADDON_SLUG" | tr '_' '-')"
            fi
            for configs_root in /app_configs /addon_configs; do
                for addon_dir in "${configs_root}"/*_ebusd; do
                    if [ -d "$addon_dir" ]; then
                        add_reload_candidate "$(basename "$addon_dir" | tr '_' '-')"
                    fi
                done
            done
            discover_supervisor_ebusd_hosts || true

            is_ha_env=0
            if [ "$DETECTED_ENV" = "ha_addon" ] || [ "$DETECTED_ENV" = "ha_share" ]; then
                is_ha_env=1
            else
                case "$TARGET_DIR" in
                    /share/*|/app_configs/*|/addon_configs/*) is_ha_env=1 ;;
                esac
            fi

            if [ "$is_ha_env" -eq 1 ]; then
                # Try known Home Assistant eBUSd add-on hostnames before loopback
                add_reload_candidate "b4d7ad18-ebusd"
                add_reload_candidate "2ad9b828-ebusd"
                add_reload_candidate "local-ebusd"
                add_reload_candidate "ebusd"
                add_reload_candidate "127.0.0.1"
            else
                add_reload_candidate "127.0.0.1"
                add_reload_candidate "ebusd"
            fi
        fi

        reload_tool=""
        if command -v ebusctl >/dev/null 2>&1; then
            reload_tool="ebusctl"
        elif command -v nc >/dev/null 2>&1; then
            reload_tool="nc"
        fi

        log ""
        if [ -z "$reload_tool" ]; then
            log "Warning: neither 'ebusctl' nor 'nc' is available; please restart eBUSd manually."
        else
            last_reload_err=""
            for reload_host in $RELOAD_CANDIDATES; do
                reload_out=""
                if [ "$reload_tool" = "ebusctl" ]; then
                    if reload_out=$(ebusctl -s "$reload_host" -p "$EBUSD_PORT" reload 2>&1); then
                        case "$reload_out" in
                            *done*)
                                log "Sending 'reload' to eBUSd (${reload_host}:${EBUSD_PORT})..."
                                log "$reload_out"
                                RELOAD_OK=1
                                break
                                ;;
                        esac
                    fi
                else
                    if reload_out=$(printf 'reload\n' | nc -w 5 "$reload_host" "$EBUSD_PORT" 2>&1); then
                        case "$reload_out" in
                            *done*)
                                log "Sending 'reload' to eBUSd (${reload_host}:${EBUSD_PORT})..."
                                log "$reload_out"
                                RELOAD_OK=1
                                break
                                ;;
                        esac
                    fi
                fi
                if [ -n "$reload_out" ]; then
                    last_reload_err="${reload_host}: ${reload_out}"
                fi
            done

            if [ "$RELOAD_OK" -eq 0 ]; then
                log "Warning: eBUSd reload failed across tried hosts (${RELOAD_CANDIDATES}) on port ${EBUSD_PORT}; please restart eBUSd manually (or pass --ebusd-host <HOST>)."
                [ -n "$last_reload_err" ] && log "Last error: ${last_reload_err}"
            fi
        fi
    fi
fi

# Helpful next steps
if [ "$DRY_RUN" -eq 0 ] && [ $((INSTALLED + UPDATED)) -gt 0 ]; then
    log ""
    if [ "$RELOAD_OK" -eq 1 ] && [ "$IS_FRESH_INSTALL" -eq 0 ]; then
        log "eBUSd reloaded the updated CSVs live (no add-on/service restart needed)."
    else
        log "Next steps:"
        if [ "$DETECTED_ENV" = "ha_addon" ]; then
            if [ "$IS_FRESH_INSTALL" -eq 1 ]; then
                log "  1. Open Settings -> Apps/Add-ons -> eBUSd -> Configuration."
                log "  2. Disable 'Seed HA MQTT integration config' (seed_mqtt_cfg: false)."
                log "  3. Add these commandline_options:"
                log "       --mqttjson"
                log "       --configpath=/config/ebusd-configuration/en"
                log "       --scanconfig"
                log "       --accesslevel=*"
                log "       --mqtttopic=ebusd/%circuit/%name"
                log "       --mqttvar=filter-direction=r|u|^w"
                log "  4. Restart the eBUSd add-on."
            else
                log "  - Restart the eBUSd add-on (Settings -> Apps/Add-ons -> eBUSd -> Restart) to load the updated CSVs."
            fi
        elif [ "$DETECTED_ENV" = "linux" ]; then
            log "  - Restart eBUSd: sudo systemctl restart ebusd"
        else
            log "  - Make sure eBUSd uses '--configpath=${TARGET_DIR}' and restart eBUSd."
        fi
    fi
fi
