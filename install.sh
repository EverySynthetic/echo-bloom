#!/usr/bin/env bash
# Echo Bloom installer
# Usage (the one command; version.py INSTALL_COMMAND, held by tests/test_install_command.py):
#   curl -fsSL https://raw.githubusercontent.com/EverySynthetic/echo-bloom/main/install.sh -o ~/echo-bloom-install.sh && bash ~/echo-bloom-install.sh

set -euo pipefail

# Flags. A person normally passes none: the script works out whether this is a first install or an update.
#   --check        say what an update would change, change nothing
#   --yes, -y      do not ask "Update now?" (the app's Update button uses this)
#   --install      run the full first-time install again, even if Echo Bloom is already here
#   --which-mode   print "update" or "install" and stop
#   --local-only   make an existing install answer on this computer only (older installs answered to the whole network)
EB_YES=false; EB_CHECK=false; EB_FORCE_INSTALL=false; EB_WHICH=false; EB_LOCAL_ONLY=false
for _eb_arg in "$@"; do
    case "$_eb_arg" in
        --yes|-y) EB_YES=true ;;
        --check) EB_CHECK=true ;;
        --install|--reinstall) EB_FORCE_INSTALL=true ;;
        --which-mode) EB_WHICH=true ;;
        --local-only) EB_LOCAL_ONLY=true ;;
    esac
done

# Are we on a real terminal? This MUST be answered before the tee redirect
# below, because after it fd 1 is a pipe and [[ -t 1 ]] is false forever. The
# whiptail detection used to run after the redirect, so it was always false and
# every whiptail branch in this file was dead code on every machine ever.
if [ -t 1 ] && [ -w /dev/tty ]; then REAL_TTY=true; else REAL_TTY=false; fi

# Log everything so crashes leave a trail. Private to this user: the log
# carries the remote setup code, and a fixed /tmp path was readable by (or
# pre-creatable by) every other account on the machine.
INSTALL_LOG="${EB_INSTALL_LOG:-${XDG_STATE_HOME:-$HOME/.local/state}/echo_bloom/install.log}"
mkdir -p "$(dirname "$INSTALL_LOG")" 2>/dev/null || true
( umask 077; : >> "$INSTALL_LOG" ) 2>/dev/null || true
chmod 600 "$INSTALL_LOG" 2>/dev/null || true
exec > >(tee -a "$INSTALL_LOG") 2>&1
echo "=== Echo Bloom install $(date) ==="

# Exit trap — record the line number if we bail
_eb_on_exit() {
    local rc=$1 line=$2
    echo "INSTALL EXIT: line $line, exit $rc" >> "$INSTALL_LOG"
    # An update that dies must not look like one that finished.
    if [[ $rc -ne 0 && "${EB_UPDATING:-}" == 1 ]]; then
        echo ""
        echo "  The update stopped before it finished (code $rc). Your AI, its memory and its settings were not touched."
        echo "  Run the install command from our page once more; it fetches a fresh copy of this script."
    fi
}
trap '_eb_on_exit $? $LINENO' EXIT

# Installer needs an interactive terminal for model selection and password setup.
if [ ! -t 0 ] && ! $EB_YES && ! $EB_CHECK && ! $EB_WHICH && ! $EB_LOCAL_ONLY; then
    echo ""
    echo "  Echo Bloom installer requires an interactive terminal."
    echo "  Download it first, then run it, so it can ask you questions:"
    echo ""
    echo "    curl -fsSL https://raw.githubusercontent.com/EverySynthetic/echo-bloom/main/install.sh -o ~/echo-bloom-install.sh && bash ~/echo-bloom-install.sh"
    echo ""
    exit 1
fi

# macOS: no systemd, no loginctl. Service management goes through launchd
# instead (see install_service() and deploy_scripts()). Hardware detection
# that reads /proc/meminfo needs a sysctl-based equivalent — that's a
# separate, not-yet-done piece; IS_MACOS lets that code branch cleanly
# without every caller needing to know the platform.
IS_MACOS=false
if [[ "$(uname -s)" == "Darwin" ]]; then
    IS_MACOS=true
    echo ""
    echo "  macOS support is new — you're an early tester, not a guinea pig"
    echo "  we're hiding that from. If something looks wrong, the log is at"
    echo "  $INSTALL_LOG and we want to hear about it."
    echo ""
fi

# USER is unset under `su -`, cron and some containers; with set -u that killed the
# install at the linger step, after naming and the password. Found 2026-10-15.
USER="${USER:-$(id -un)}"
APP_DIR="$HOME/echo_bloom"
SERVICE_NAME="echo_bloom"
PORT=8090

# ── Colors ────────────────────────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
AMBER='\033[0;33m'
CYAN='\033[0;36m'
DIM='\033[2m'
BOLD='\033[1m'
NC='\033[0m'

ok()   { echo -e "${GREEN}✓${NC} $*"; }
info() { echo -e "${CYAN}→${NC} $*"; }
warn() { echo -e "${AMBER}!${NC} $*"; }
die()  { echo -e "${RED}✗${NC} $*" >&2; exit 1; }

# Product-line guard: refuse to touch a KinLife install (11-03 trap).
_pl_guard="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)/product_line_guard.sh"
if [ -f "$_pl_guard" ]; then
    # shellcheck disable=SC1090
    . "$_pl_guard"
else
    echo_bloom_data_dir() { printf '%s\n' "${ECHO_BLOOM_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/echo_bloom}"; }
    product_line_read() {
        local f="${1:-}/PRODUCT_LINE"
        [ -f "$f" ] || { printf '\n'; return 0; }
        grep -v '^[[:space:]]*#' "$f" 2>/dev/null | head -1 | tr -d '\r' | tr '[:upper:]' '[:lower:]' | awk '{print $1}'
    }
    product_line_has_house_fingerprint() {
        local km="${1:-}/scripts/kin_memory.py"
        [ -f "$km" ] || return 1
        grep -q 'def get_ambush' "$km" 2>/dev/null
    }
    product_line_refuse_kinlife() {
        local line; line=$(product_line_read "${1:-}")
        if [ "$line" = "kinlife" ]; then
            echo "" >&2
            echo "  This is a KinLife install. Echo Bloom's installer will not touch it." >&2
            echo "  (PRODUCT_LINE=kinlife in $1)" >&2
            echo "" >&2
            return 1
        fi
        if product_line_has_house_fingerprint "${1:-}"; then
            echo "" >&2
            echo "  This is a KinLife install. Echo Bloom's installer will not touch it." >&2
            echo "  (house fingerprint: scripts/kin_memory.py defines get_ambush in $1)" >&2
            echo "" >&2
            return 1
        fi
        return 0
    }
    product_line_write() {
        mkdir -p "$1" && printf '%s\n' "$2" > "$1/PRODUCT_LINE"
    }

fi

banner() {
cat << 'EOF'

  ███████╗ ██████╗██╗  ██╗ ██████╗     ██████╗ ██╗      ██████╗  ██████╗ ███╗   ███╗
  ██╔════╝██╔════╝██║  ██║██╔═══██╗    ██╔══██╗██║     ██╔═══██╗██╔═══██╗████╗ ████║
  █████╗  ██║     ███████║██║   ██║    ██████╔╝██║     ██║   ██║██║   ██║██╔████╔██║
  ██╔══╝  ██║     ██╔══██║██║   ██║    ██╔══██╗██║     ██║   ██║██║   ██║██║╚██╔╝██║
  ███████╗╚██████╗██║  ██║╚██████╔╝    ██████╔╝███████╗╚██████╔╝╚██████╔╝██║ ╚═╝ ██║
  ╚══════╝ ╚═════╝╚═╝  ╚═╝ ╚═════╝     ╚═════╝ ╚══════╝ ╚═════╝  ╚═════╝╚═╝     ╚═╝

  Your AI deserves a home. Not a session. A home.

EOF
}

# ── Transient terminal output ────────────────────────────────────────────────
# Progress bars and spinners are \r animations. Through the tee pipe they
# render as a freeze-then-dump and fill the install log with hundreds of block
# characters, so they go straight to the terminal or nowhere at all.
tty_out() {
    $REAL_TTY || return 0
    # shellcheck disable=SC2059
    printf "$@" > /dev/tty
}

# ── Asking questions when the script itself is the input ──────────────────────
# `curl ... | bash` makes stdin the SCRIPT, so a bare `read` swallows the next lines of the installer (or hangs), and
# whiptail takes its keys from the pipe. Questions are read from the terminal (/dev/tty) when there is one. When there
# is none (cron, ssh without a terminal, a pipe with no tty) nothing is asked: the default is taken and said plainly.
# When stdin is already a terminal (run as `bash install.sh`) it is used; when it is a pipe, /dev/tty is.
_tty_ok() { [ -t 0 ] || { [ -r /dev/tty ] && [ -w /dev/tty ] && ( : </dev/tty ) 2>/dev/null; }; }
_tty_src() { if [ -t 0 ]; then echo /dev/stdin; else echo /dev/tty; fi; }

_ask() {   # _ask VAR "prompt"   -> VAR gets the answer, or "" (the caller's own default) when there is no terminal
    local __var=$1 __prompt=$2 __ans=""
    if _tty_ok; then
        IFS= read -rp "$__prompt" __ans <"$(_tty_src)" || __ans=""
    else
        printf '%s(no terminal to ask on: taking the default)\n' "$__prompt" >&2
    fi
    printf -v "$__var" '%s' "$__ans"
}

# ── Check for whiptail, fall back to plain numbered list ─────────────────────
# TERM=dumb is what non-interactive shells and some CI/SSH setups report;
# whiptail on it renders unusable garbage.
HAS_WHIPTAIL=false
command -v whiptail &>/dev/null && [[ -n "${TERM:-}" ]] && [[ "${TERM}" != "dumb" ]] \
    && $REAL_TTY && _tty_ok && HAS_WHIPTAIL=true

# ── Detect VRAM ───────────────────────────────────────────────────────────────
# Echoes three numbers: "<total GB> <card count> <largest single card GB>".
#
# The model tiers are gated on the TOTAL, because Ollama really does split a
# model across cards. But the total on its own is a half-truth: 16GB + 11GB
# unlocks a tier no single card in the machine can hold, and the customer was
# never told the model would be split — so a two-card box could pick something
# that runs, just much slower than the number implied. Report all three and
# say plainly when a split is coming.
#
# Runs in a subshell via $(...), so these have to come back on stdout — set as
# globals from in here they would be discarded.
detect_vram() {
    local vram=0 count=0 largest=0
    local total_mb=0
    if [[ "$IS_MACOS" == "true" ]]; then
        # NEVER take the first bare digit in SPDisplaysDataType. That dump
        # leads with GPU core count or a Retina width (2560). We used to
        # report that as GB of VRAM and pick a model off the lie.
        local sp="" gb=""
        sp=$(system_profiler SPDisplaysDataType 2>/dev/null || true)
        if [[ -n "$sp" ]]; then
            gb=$(echo "$sp" | grep -iE 'Unified Memory|VRAM \(Total\)|VRAM \(Dynamic|Total VRAM' \
                | grep -oE '[0-9]+' | head -1 || true)
            if [[ "$gb" =~ ^[0-9]+$ ]] && [[ "$gb" -gt 64 ]]; then
                gb=$(( gb / 1024 ))
            fi
        fi
        if [[ ! "$gb" =~ ^[0-9]+$ ]] || [[ "${gb:-0}" -eq 0 ]]; then
            # Apple Silicon: the GPU eats unified memory. RAM is the honest pool.
            if [[ "$(uname -m)" == "arm64" ]]; then
                local bytes=0
                bytes=$(sysctl -n hw.memsize 2>/dev/null || echo 0)
                if [[ "$bytes" =~ ^[0-9]+$ ]] && [[ "$bytes" -gt 0 ]]; then
                    gb=$(( bytes / 1024 / 1024 / 1024 ))
                fi
            fi
        fi
        if [[ "$gb" =~ ^[0-9]+$ ]] && [[ "$gb" -gt 0 ]]; then
            vram=$gb
            count=1
            largest=$gb
        fi
    elif command -v nvidia-smi &>/dev/null; then
        local per_card=""
        per_card=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null \
            | tr -d ' ' | grep -E '^[0-9]+$') || per_card=""
        if [[ -n "$per_card" ]]; then
            total_mb=$(echo "$per_card" | awk '{sum += $1} END {print sum+0}')
            count=$(echo "$per_card" | wc -l | tr -d ' ')
            largest=$(( $(echo "$per_card" | sort -rn | head -1) / 1024 ))
        fi
        if [[ "$total_mb" =~ ^[0-9]+$ ]] && [[ "$total_mb" -gt 0 ]]; then
            vram=$(( total_mb / 1024 ))
        fi
    elif command -v rocm-smi &>/dev/null; then
        local raw=0
        raw=$(rocm-smi --showmeminfo vram 2>/dev/null | grep -i 'total' \
            | grep -oP '\d+' | awk '{sum += $1} END {print sum+0}') || raw=0
        [[ "$raw" =~ ^[0-9]+$ ]] && vram=$(( raw / 1024 / 1024 )) || vram=0
        # rocm-smi's per-card breakdown isn't parsed here; treat it as one pool.
        [[ $vram -gt 0 ]] && { count=1; largest=$vram; }
    fi
    echo "$vram $count $largest"
}

# ── Detect RAM (in GB) ────────────────────────────────────────────────────────
detect_ram() {
    local ram_kb=0
    if [[ "$IS_MACOS" == "true" ]]; then
        # macOS: sysctl hw.memsize (bytes) → GB. Unified memory on Apple Silicon
        # is the main RAM pool.
        local bytes=0
        bytes=$(sysctl -n hw.memsize 2>/dev/null || echo 0)
        [[ "$bytes" =~ ^[0-9]+$ ]] && ram_kb=$(( bytes / 1024 )) || ram_kb=0
    else
        ram_kb=$(grep MemTotal /proc/meminfo 2>/dev/null | awk '{print $2}') || ram_kb=0
        [[ "$ram_kb" =~ ^[0-9]+$ ]] || ram_kb=0
    fi
    echo $(( ram_kb / 1024 / 1024 ))
}

# ── Detect AVX2 ───────────────────────────────────────────────────────────────
has_avx2() {
    if [[ "$IS_MACOS" == "true" ]]; then
        # macOS: AVX2 is x86-only. Apple Silicon uses different vector extensions;
        # the sysctl check returns false correctly on ARM.
        sysctl -n machdep.cpu.features 2>/dev/null | grep -q AVX2 && echo true || echo false
    else
        grep -q avx2 /proc/cpuinfo && echo true || echo false
    fi
}

# ── Check which models are already installed in Ollama ────────────────────────
INSTALLED_MODELS=()
detect_installed_models() {
    if command -v ollama &>/dev/null; then
        while IFS= read -r line; do
            local name
            name=$(echo "$line" | awk '{print $1}')
            if [[ -n "$name" && "$name" != "NAME" ]]; then
                INSTALLED_MODELS+=("$name")
            fi
        done < <(ollama list 2>/dev/null)
    fi
}

is_installed() {
    local model=$1
    for m in "${INSTALLED_MODELS[@]:-}"; do
        [[ "$m" == "$model" || "$m" == "${model}:latest" ]] && return 0
    done
    return 1
}

# ── Embedding models can't hold a conversation ───────────────────────────────
# Don's A15 (2026-09-24) had nomic-embed-text installed, and the menu offered
# it as item 1, the highlighted default: Enter gave a Kin that can't talk and
# a naming ritual that failed. They stay in INSTALLED_MODELS (is_installed()
# is how the embedding pull below knows to skip), just never as a chat choice.
_is_embedding_model() {
    local m; m="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')"     # not ${1,,}: a Mac's bash is 3.2
    m="${m%%:*}"; m="${m##*/}"
    case "$m" in
        *embed*|bge*|all-minilm*|paraphrase-multilingual*) return 0 ;;
    esac
    return 1
}

# ── Helper: add model only if not already listed as [installed] at top ────────
_add_model() {
    is_installed "$1" && return 0
    MODEL_IDS+=("$1")
    MODEL_LABELS+=("$2")
}

# ── Build model menu options (Gem's registry) ────────────────────────────────
# Returns parallel arrays: MODEL_IDS and MODEL_LABELS
build_model_menu() {
    local vram=$1
    local ram=$2

    MODEL_IDS=()
    MODEL_LABELS=()

    # Prepend already-installed models at the top
    if [[ ${#INSTALLED_MODELS[@]} -gt 0 ]]; then
        for m in "${INSTALLED_MODELS[@]}"; do
            _is_embedding_model "$m" && continue
            MODEL_IDS+=("$m")
            MODEL_LABELS+=("$(printf '%-35s [installed]' "$m")")
        done
    fi

    # Tier 1 — always available (2+ GB VRAM or CPU-only)
    _add_model "llama3.2:3b"        "llama3.2:3b        [2.0 GB]  Meta — lightweight, fast conversational"
    _add_model "qwen2.5-coder:1.5b" "qwen2.5-coder:1.5b [1.2 GB]  Coding specialist, fast autocomplete"
    _add_model "phi4-mini"          "phi4-mini          [2.3 GB]  Microsoft 3.8B — high reasoning density"

    # A 7B at Q4 on a 6GB card. Don's A15 (1660 Ti 6GB) was offered 3-4B
    # only; Ollama's default qwen2.5:7b tag is Q4_K_M at 4.7GB, which leaves
    # room for the 2-8K context a Kin uses. Labelled with its real size.
    if [[ $vram -ge 6 ]]; then
        _add_model "qwen2.5:7b"     "qwen2.5:7b         [4.7 GB]  7B at Q4 — the most that fits 6GB, snug"
    fi

    # Tier 2 — 8+ GB VRAM or 16+ GB RAM (CPU offload)
    # 6-7GB cards: context spills to RAM on 8B+ models — use tier 1 or the door below
    if [[ $vram -ge 8 ]] || [[ $ram -ge 16 && $vram -eq 0 ]]; then
        _add_model "llama3.1:8b"      "llama3.1:8b        [5.0 GB]  Reliable open-weights standard"
        _add_model "qwen2.5-coder:7b" "qwen2.5-coder:7b   [5.0 GB]  King of 8GB coding models"
        _add_model "deepseek-r1:8b"   "deepseek-r1:8b     [5.0 GB]  Step-by-step reasoning specialist"
        _add_model "gemma2:9b"        "gemma2:9b          [5.5 GB]  Strong prose, deep context"
    fi

    # Tier 3 — 12+ GB VRAM
    if [[ $vram -ge 12 ]]; then
        _add_model "llama3.1:8b-q8_0" "llama3.1:8b-q8_0   [8.5 GB]  Max quality 8B — full precision"
        _add_model "deepseek-r1:14b"  "deepseek-r1:14b    [9.0 GB]  Heavy analytical reasoning"
        _add_model "qwen2.5:14b"      "qwen2.5:14b        [9.0 GB]  Strong multilingual + structured output"
    fi

    if [[ $vram -ge 16 ]]; then
        _add_model "mistral-small:24b" "mistral-small:24b  [15.0 GB] Agentic logic, concise writing"
    fi

    # Tier 4 — 20+ GB VRAM
    if [[ $vram -ge 20 ]]; then
        _add_model "mixtral:8x7b"      "mixtral:8x7b       [16.0 GB] Classic MoE, 47B effective params"
        _add_model "deepseek-r1:32b"   "deepseek-r1:32b    [20.0 GB] Top-tier open reasoning"
        _add_model "qwen2.5-coder:32b" "qwen2.5-coder:32b  [20.0 GB] Frontier local coding"
    fi

    if [[ $vram -ge 48 ]]; then
        _add_model "llama3.3:70b" "llama3.3:70b       [40.0 GB] Ultimate local dense — needs 48GB+ VRAM"
    fi
}

# ── Build overflow list: models above the detected VRAM threshold ─────────────
# Populates OVERFLOW_IDS and OVERFLOW_LABELS.
# Skips anything already in MODEL_IDS (already shown in the safe list).
OVERFLOW_IDS=()
OVERFLOW_LABELS=()

build_overflow_model_menu() {
    local vram=$1
    OVERFLOW_IDS=()
    OVERFLOW_LABELS=()

    _in_safe_list() {
        local id=$1
        for m in "${MODEL_IDS[@]:-}"; do [[ "$m" == "$id" ]] && return 0; done
        return 1
    }

    _add_overflow() {
        local id=$1 needs=$2 desc=$3
        _in_safe_list "$id" && return 0
        OVERFLOW_IDS+=("$id")
        OVERFLOW_LABELS+=("$(printf '%-22s needs %-5s · you have %dGB   %s' "$id" "$needs" "$vram" "$desc")")
    }

    _add_overflow "llama3.1:8b"       "8GB"  "⚠ context will spill to RAM on <8GB"
    _add_overflow "qwen2.5-coder:7b"  "8GB"  "⚠ context will spill to RAM on <8GB"
    _add_overflow "deepseek-r1:8b"    "8GB"  "⚠ context will spill to RAM on <8GB"
    _add_overflow "gemma2:9b"         "8GB"  "⚠ may crash or refuse to load on <8GB"
    _add_overflow "llama3.1:8b-q8_0"  "12GB" "⚠ very slow or OOM on <12GB"
    _add_overflow "deepseek-r1:14b"   "12GB" "⚠ very slow or OOM on <12GB"
    _add_overflow "qwen2.5:14b"       "12GB" "⚠ very slow or OOM on <12GB"
    _add_overflow "mistral-small:24b" "16GB" "⚠ will not fit, OOM likely"
    _add_overflow "mixtral:8x7b"      "20GB" "⚠ will not fit, OOM likely"
    _add_overflow "deepseek-r1:32b"   "20GB" "⚠ will not fit, OOM likely"
    _add_overflow "qwen2.5-coder:32b" "20GB" "⚠ will not fit, OOM likely"
    _add_overflow "llama3.3:70b"      "48GB" "⚠ will not fit, OOM likely"
}

# ── Pick model via whiptail ───────────────────────────────────────────────────
pick_model_whiptail() {
    local vram=$1
    local ram=$2
    local title=" Echo Bloom — Model Selection "
    local in_overflow=false

    build_overflow_model_menu "$vram"

    while true; do
        local menu_args=() i=1 cur_ids cur_labels msg

        if $in_overflow; then
            cur_ids=("${OVERFLOW_IDS[@]}")
            cur_labels=("${OVERFLOW_LABELS[@]}")
            msg="$(printf '⚠  These models exceed your detected VRAM (%dGB).\nThey may run slowly, crash, or fail to load. You were warned.' "$vram")"
        else
            cur_ids=("${MODEL_IDS[@]}")
            cur_labels=("${MODEL_LABELS[@]}")
            if [[ ${GPU_COUNT:-1} -gt 1 ]]; then
                msg="$(printf 'Detected: %dGB VRAM across %d cards (largest %dGB) · %dGB RAM\nAnything over %dGB is split across cards — works, but slower.\n\nChoose the model your AI will think with:' \
                    "$vram" "$GPU_COUNT" "$GPU_LARGEST" "$ram" "$GPU_LARGEST")"
            else
                msg="$(printf 'Detected: %dGB VRAM · %dGB RAM\nChoose the model your AI will think with:' "$vram" "$ram")"
            fi
        fi

        # whiptail doesn't jump to a typed number: on Don's A15, "3" then
        # Enter picked item 1 (reproduced 2026-09-24). Say so on the menu.
        msg+=$'\n\nUse the arrow keys to move, Enter to choose. Typing a number does not select it.'

        for label in "${cur_labels[@]}"; do
            menu_args+=("$i" "$label")
            ((i++))
        done

        # Show the door only when on the safe list and there's something behind it
        if ! $in_overflow && [[ ${#OVERFLOW_IDS[@]} -gt 0 ]]; then
            menu_args+=("X" "⚠  I wouldn't do this — show models beyond my VRAM")
        fi

        # whiptail draws its UI on stdout and returns the selection on stderr,
        # hence the fd shuffle. stdout must go to /dev/tty, not to fd 2 — the
        # tee redirect at the top of this file makes BOTH 1 and 2 a pipe, and
        # cursor addressing through a pipe is unreadable garbage.
        local choice
        choice=$(whiptail --title "$title" \
            --menu "$msg" \
            22 82 10 \
            "${menu_args[@]}" \
            3>&1 1>/dev/tty 2>&3 <"$(_tty_src)") || return 1

        if [[ "$choice" == "X" ]]; then
            in_overflow=true
            continue
        fi

        if $in_overflow; then
            SELECTED_MODEL="${OVERFLOW_IDS[$((choice - 1))]}"
        else
            SELECTED_MODEL="${MODEL_IDS[$((choice - 1))]}"
        fi
        break
    done
}

# ── Pick model via plain numbered list (no whiptail) ─────────────────────────
pick_model_plain() {
    local vram=$1
    local ram=$2
    local in_overflow=false

    if ! _tty_ok; then
        SELECTED_MODEL="${MODEL_IDS[0]}"
        info "No terminal to ask on, so ${SELECTED_MODEL} was chosen for you. You can change the model later in Echo Bloom."
        return 0
    fi

    build_overflow_model_menu "$vram"

    while true; do
        local cur_ids cur_labels
        echo

        if $in_overflow; then
            cur_ids=("${OVERFLOW_IDS[@]}")
            cur_labels=("${OVERFLOW_LABELS[@]}")
            echo -e "${RED}${BOLD}⚠  WARNING: These models exceed your detected VRAM (${vram}GB).${NC}"
            echo -e "${RED}   They may run slowly, crash, or fail to load entirely.${NC}"
            echo -e "${RED}   You were warned. No refunds on your time.${NC}"
        else
            cur_ids=("${MODEL_IDS[@]}")
            cur_labels=("${MODEL_LABELS[@]}")
            echo -e "${BOLD}Available models for your hardware (${vram}GB VRAM · ${ram}GB RAM):${NC}"
            if [[ ${GPU_COUNT:-1} -gt 1 ]]; then
                echo -e "${DIM}  ${GPU_COUNT} cards, largest is ${GPU_LARGEST}GB — anything over that is split across them.${NC}"
            fi
        fi

        echo
        local i=1
        for label in "${cur_labels[@]}"; do
            printf "  %2d)  %s\n" "$i" "$label"
            ((i++))
        done

        if ! $in_overflow && [[ ${#OVERFLOW_IDS[@]} -gt 0 ]]; then
            echo
            echo -e "   X)  ${AMBER}⚠  I wouldn't do this — show models beyond my VRAM${NC}"
        fi

        echo
        while true; do
            _ask choice "  Enter number (or X): "
            if [[ "$choice" == [xX] ]] && ! $in_overflow && [[ ${#OVERFLOW_IDS[@]} -gt 0 ]]; then
                in_overflow=true
                break
            fi
            if [[ "$choice" =~ ^[0-9]+$ ]] && \
               [[ "$choice" -ge 1 ]] && \
               [[ "$choice" -le "${#cur_ids[@]}" ]]; then
                if $in_overflow; then
                    SELECTED_MODEL="${OVERFLOW_IDS[$((choice - 1))]}"
                else
                    SELECTED_MODEL="${MODEL_IDS[$((choice - 1))]}"
                fi
                return 0
            fi
            warn "Enter a number between 1 and ${#cur_ids[@]}${OVERFLOW_IDS:+, or X}"
        done
    done
}

# ── Preflight: check all deps, ask once, install everything ───────────────────
preflight() {
    echo
    echo -e "${BOLD}Checking your system...${NC}"
    echo

    # Detect package manager
    PKG_MGR=""
    if command -v pacman  &>/dev/null; then PKG_MGR="pacman"
    elif command -v apt-get &>/dev/null; then PKG_MGR="apt"
    elif command -v dnf    &>/dev/null; then PKG_MGR="dnf"
    elif command -v brew   &>/dev/null; then PKG_MGR="brew"
    fi

    # Check each requirement
    local need_python=false need_pip=false need_git=false need_curl=false need_ollama=false
    local missing_labels=()

    if command -v python3 &>/dev/null && python3 -c "import sys" >/dev/null 2>&1; then
        ok "Python 3      — found ($(python3 --version 2>&1 | awk '{print $2}'))"
    elif command -v python3 &>/dev/null; then
        warn "Python 3      — /usr/bin/python3 is the Xcode stub, not an interpreter"
        need_python=true; missing_labels+=("python3")
    else
        warn "Python 3      — not found"
        need_python=true; missing_labels+=("python3")
    fi

    if command -v pip3 &>/dev/null || python3 -m pip --version &>/dev/null 2>&1; then
        ok "pip           — found"
    else
        warn "pip           — not found"
        need_pip=true; missing_labels+=("pip")
    fi

    if command -v git &>/dev/null; then
        ok "git           — found"
    else
        warn "git           — not found"
        need_git=true; missing_labels+=("git")
    fi

    if command -v curl &>/dev/null; then
        ok "curl          — found"
    else
        warn "curl          — not found"
        need_curl=true; missing_labels+=("curl")
    fi

    if command -v ollama &>/dev/null; then
        ok "Ollama        — found ($(ollama --version 2>/dev/null | head -1 || echo 'installed'))"
    else
        warn "Ollama        — not found"
        need_ollama=true; missing_labels+=("Ollama")
    fi

    # All good
    if [[ ${#missing_labels[@]} -eq 0 ]]; then
        echo
        ok "Everything looks good. Starting installation."
        return 0
    fi

    # Show what's missing and ask once
    echo
    echo -e "${AMBER}  Missing: ${missing_labels[*]}${NC}"
    if $need_ollama; then
        echo
        echo "  Ollama is the engine that runs AI models locally on your computer."
        echo "  It's free, open source, and required for Echo Bloom to work."
    fi
    echo

    # Braces matter: without them this parsed as
    # { [[ -z $PKG_MGR ]] && $need_python; } || $need_pip || ...
    # so a box WITH a package manager but missing pip/curl got told there was
    # no package manager, and hard-exited with the wrong instructions.
    if [[ -z "$PKG_MGR" ]] && { $need_python || $need_pip || $need_git || $need_curl; }; then
        warn "No package manager detected. Can't auto-install system packages."
        echo "  Install manually: ${missing_labels[*]}"
        echo "  Then re-run this installer."
        # python3 is not optional and never was — the naming ritual, the config
        # writer, the lifecycle scripts and the app itself are all Python.
        # Continuing without it only moves the failure somewhere less legible,
        # after Ollama and a multi-gigabyte model have already been installed.
        $need_python && die "python3 is required and can't be installed automatically here."
        $need_ollama || exit 1
    fi

    _ask yn "  Install missing dependencies now? [Y/n] "
    [[ "${yn:-Y}" =~ ^[Nn] ]] && die "Install the items above and re-run."
    echo

    # Install system packages in one shot
    _install_pkg() {
        local apt_name=$1 pacman_name=$2 dnf_name=$3
        case "$PKG_MGR" in
            pacman) sudo pacman -S --noconfirm "$pacman_name" ;;
            apt)
                # A fresh Ubuntu/Debian image has no package index: install fails
                # with "Unable to locate package". Refresh once, best effort.
                if [[ -z "${_APT_REFRESHED:-}" ]]; then
                    sudo apt-get update -qq || true
                    _APT_REFRESHED=1
                fi
                sudo apt-get install -y "$apt_name" ;;
            dnf)    sudo dnf install -y        "$dnf_name"    ;;
            brew)   brew install "${apt_name/python3-pip/python}" ;;  # pip ships inside brew's python
        esac
    }

    if $need_python; then
        info "Installing Python 3..."
        _install_pkg python3 python python3 && ok "Python 3 installed."
    fi

    if $need_pip; then
        info "Installing pip..."
        if python3 -m ensurepip --upgrade &>/dev/null 2>&1; then
            ok "pip installed via ensurepip."
        else
            _install_pkg python3-pip python-pip python3-pip && ok "pip installed."
        fi
    fi

    if $need_git; then
        info "Installing git..."
        _install_pkg git git git && ok "git installed."
    fi

    if $need_curl; then
        info "Installing curl..."
        _install_pkg curl curl curl && ok "curl installed."
    fi

    if $need_ollama; then
        if [[ "$IS_MACOS" == "true" ]]; then
            # ollama.com/install.sh is the Linux installer. On Darwin it
            # prints instructions and can exit 0, after which we said
            # "Ollama installed" and it was not.
            die "Install the Ollama Mac app from https://ollama.com/download , open it once (menu-bar llama), then re-run this installer."
        fi
        info "Installing Ollama (this may take a minute)..."
        # Ollama's own installer extracts a .zst archive and stops with
        # "This version requires zstd" when the zstd tool is missing.
        if ! command -v zstd &>/dev/null; then
            _install_pkg zstd zstd zstd || warn "Could not install zstd; Ollama's installer may stop and ask for it."
        fi
        curl -fsSL https://ollama.com/install.sh | sh \
            || die "Ollama install failed. Visit https://ollama.com to install manually, then re-run."
        ok "Ollama installed."
    fi

    echo
    ok "All dependencies ready."
}

# ── Make sure Ollama is actually responding before we try to use it ───────────
ensure_ollama_running() {
    # Already up — nothing to do
    curl -s --max-time 2 http://localhost:11434/api/version &>/dev/null && return 0

    info "Starting Ollama..."

    # Launch directly as a user process — no sudo, always works
    ollama serve &>/dev/null &
    disown 2>/dev/null || true

    # Give it up to 15s to respond
    local waited=0
    while ! curl -s --max-time 1 http://localhost:11434/api/version &>/dev/null; do
        sleep 1
        waited=$((waited + 1))
        [[ $waited -ge 15 ]] && break
    done

    # If direct launch didn't work, try the system service (requires sudo — last resort)
    if ! curl -s --max-time 1 http://localhost:11434/api/version &>/dev/null; then
        if command -v systemctl &>/dev/null; then
            systemctl --user start ollama 2>/dev/null || true
            sudo systemctl start ollama 2>/dev/null || true
        fi
        sleep 3
    fi

    if curl -s --max-time 2 http://localhost:11434/api/version &>/dev/null; then
        ok "Ollama is running."
    else
        die "Could not start Ollama. Please run 'ollama serve' in another terminal and re-run the installer."
    fi
}

# ── Warmup: seed ~/.ollama/id_ed25519 if missing, then wait until Ollama
# answers. Used to be a 30-second sleep that always printed 100% whether or
# not anything was listening. The bar now completes when /api/version responds,
# or warns at the timeout if it never did.
_ollama_warmup() {
    local total=30
    local width=40

    local _key_pid=""
    if [[ ! -f "$HOME/.ollama/id_ed25519" ]]; then
        mkdir -p "$HOME/.ollama"
        openssl genpkey -algorithm ed25519 -out "$HOME/.ollama/id_ed25519" 2>/dev/null &
        _key_pid=$!
    fi

    if curl -s --max-time 1 http://localhost:11434/api/version &>/dev/null; then
        [[ -n "$_key_pid" ]] && { wait "$_key_pid" 2>/dev/null || true; }
        ok "Ollama is answering."
        return
    fi

    info "Waiting for Ollama to answer..."
    local i j bar pct ready=false
    for ((i=1; i<=total; i++)); do
        if curl -s --max-time 1 http://localhost:11434/api/version &>/dev/null; then
            ready=true
            i=$total
        fi
        bar=""
        pct=$(( (i * 100) / total ))
        local filled=$(( (i * width) / total ))
        for ((j=0; j<filled; j++)); do bar+="█"; done
        for ((j=filled; j<width; j++)); do bar+="░"; done
        tty_out "\r  [%s] %3d%%" "$bar" "$pct"
        $ready && break
        sleep 1
    done
    tty_out "\r  [%s] %3d%%\n" "$bar" "$pct"
    $REAL_TTY || echo

    [[ -n "$_key_pid" ]] && { wait "$_key_pid" 2>/dev/null || true; }

    if $ready; then
        ok "Ollama is answering."
    else
        warn "Ollama did not answer after ${total}s — the model pull may fail."
        echo "  Start it in another terminal: ollama serve"
    fi
}

# ── Pull selected model (skip if already installed) ───────────────────────────
pull_model() {
    local model=$1
    if is_installed "$model"; then
        ok "Model already installed: $model"
        return
    fi
    # Safety net: generate the user's Ollama identity key if still missing.
    # Ollama installs as system user 'ollama'; the per-user key at
    # ~/.ollama/id_ed25519 doesn't exist until ollama runs as this user.
    if [[ ! -f "$HOME/.ollama/id_ed25519" ]]; then
        mkdir -p "$HOME/.ollama"
        openssl genpkey -algorithm ed25519 -out "$HOME/.ollama/id_ed25519" 2>/dev/null || true
    fi

    info "Pulling $model — this may take a few minutes..."
    ollama pull "$model" || die "Model download failed — re-run this installer and it will resume where it left off."
    ok "Model ready: $model"
}

# ── Install Python deps ───────────────────────────────────────────────────────
install_deps() {
    info "Installing Python dependencies..."

    # Check if requirements.txt is present
    local req="$APP_DIR/requirements.txt"
    if [[ ! -f "$req" ]]; then
        # Write a minimal one if missing
        cat > "$req" << 'REQEOF'
fastapi>=0.141,<0.142
uvicorn[standard]>=0.29.0
jinja2>=3.1.3
bcrypt>=4.1.2
python-multipart>=0.0.9
aiohttp>=3.9.3
aiofiles>=23.2.1
qdrant-client>=1.9.0
cryptography>=41.0.0
requests>=2.31.0
psutil>=5.9.0
qrcode>=7.4.2
av>=11,<19
faster-whisper>=1.0.0
piper-tts>=1.2.0
REQEOF
    fi

    # Resolve pip — pip3 by name, then python3 -m pip, then try to get it
    local pip_cmd=""
    if command -v pip3 &>/dev/null; then
        pip_cmd="pip3"
    elif python3 -m pip --version &>/dev/null 2>&1; then
        pip_cmd="python3 -m pip"
    else
        warn "pip not found — trying to bootstrap it..."
        if python3 -m ensurepip --upgrade &>/dev/null 2>&1; then
            ok "pip bootstrapped via ensurepip."
            pip_cmd="python3 -m pip"
        elif command -v pacman &>/dev/null; then
            _ask _yn "  pip is not installed. Install python-pip now? [Y/n] "
            [[ "${_yn:-Y}" =~ ^[Nn] ]] && die "pip required. Install with: sudo pacman -S python-pip"
            sudo pacman -S --noconfirm python-pip || die "pacman install failed."
            pip_cmd="pip3"
        elif command -v apt-get &>/dev/null; then
            _ask _yn "  pip is not installed. Install python3-pip now? [Y/n] "
            [[ "${_yn:-Y}" =~ ^[Nn] ]] && die "pip required. Install with: sudo apt install python3-pip"
            sudo apt-get install -y python3-pip || die "apt install failed."
            pip_cmd="pip3"
        elif command -v dnf &>/dev/null; then
            _ask _yn "  pip is not installed. Install python3-pip now? [Y/n] "
            [[ "${_yn:-Y}" =~ ^[Nn] ]] && die "pip required. Install with: sudo dnf install python3-pip"
            sudo dnf install -y python3-pip || die "dnf install failed."
            pip_cmd="pip3"
        else
            die "pip not found. Install it with your package manager and re-run."
        fi
    fi

    # Both attempts used to discard their output — the first to /dev/null, the
    # second into the log where nothing pointed at it. On a PEP 668 box that is
    # the single most common install failure there is, and the customer got a
    # one-line generic message with the actual reason thrown away.
    # (--break-system-packages first: it is required on Arch/Debian and is an
    # unknown flag on older pip, which is what the second attempt is for.)
    local pip_err="/tmp/_eb_pip.log"
    : > "$pip_err"
    _pip_try() {
        echo "--- attempt: $pip_cmd install -r requirements.txt $* ---" >> "$pip_err"
        $pip_cmd install -q -r "$req" "$@" >> "$pip_err" 2>&1
    }
    if ! _pip_try --break-system-packages && ! _pip_try; then
        {
            echo "--- pip install failed ---"
            cat "$pip_err" 2>/dev/null
            echo "--- end pip output ---"
        } >> "$INSTALL_LOG" 2>/dev/null || true
        echo
        warn "Installing Python dependencies failed. What pip said:"
        echo
        tail -n 15 "$pip_err" 2>/dev/null | sed 's/^/    /' || true
        echo
        rm -f "$pip_err"
        die "Full output in $INSTALL_LOG — then retry: $pip_cmd install -r $req"
    fi
    rm -f "$pip_err"
    ok "Dependencies installed."
}

# ── Vendor dependencies ───────────────────────────────────────────────────────
pull_vendor_kin_diary() {
    local pin_file="$APP_DIR/vendor/kin_diary.pin"
    local vendor_dir="$APP_DIR/vendor/kin_diary"
    if [[ -f "$pin_file" ]]; then
        local pin
        pin=$(tr -d '[:space:]' < "$pin_file")
        if [[ ! -d "$vendor_dir/.git" ]]; then
            info "Cloning kin_diary..."
            mkdir -p "$APP_DIR/vendor"
            git clone https://github.com/dude4511984/kin_diary.git "$vendor_dir" 2>/dev/null || \
              git clone "$HOME/kin_diary" "$vendor_dir" 2>/dev/null || true
        fi
        if [[ -d "$vendor_dir/.git" ]]; then
            (cd "$vendor_dir" && git fetch --quiet 2>/dev/null || true; git checkout --quiet "$pin" 2>/dev/null || true)
            ok "kin_diary ready at $pin"
        fi
    fi
}

# ── launchd helpers (macOS) ─────────────────────────────────────────────────────
# One label prefix for everything Echo Bloom installs, so uninstall can find
# and remove all of it by pattern instead of needing an exact remembered list.
LAUNCHD_PREFIX="com.everysynthetic.echobloom"
LAUNCHD_DIR="$HOME/Library/LaunchAgents"
LAUNCHD_LOG_DIR="$HOME/Library/Logs/EchoBloom"
# launchd starts agents with only /usr/bin:/bin:/usr/sbin:/sbin, so ollama (the Ollama app links it
# into /usr/local/bin) and Homebrew tools (/opt/homebrew/bin on Apple Silicon) were not found when
# the app or a Kin job started them. Every plist below sets this PATH.
LAUNCHD_PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"

# launchd does not inherit Homebrew PATH. Prefer a python that can
# actually import, not the first `python3` on PATH (often the Xcode stub).
_real_python() {
    local p
    for p in /opt/homebrew/bin/python3 /usr/local/bin/python3 "$(command -v python3 2>/dev/null || true)"; do
        [[ -n "$p" && -x "$p" ]] || continue
        "$p" -c "import sys" >/dev/null 2>&1 && { echo "$p"; return 0; }
    done
    command -v python3
}

# launchctl_load PATH — (re)load a plist. `load -w` is the long-documented,
# still-functional path across current macOS versions; if Apple ever removes
# it, this is the one place that needs to become bootstrap/enable.
# What a launch agent says about starting at login. EB_LOGIN is decided once per run (_eb_login_decide).
# No KeepAlive when it is off: launchd starts a KeepAlive job the moment it is loaded, login or not.
_mac_login_xml() {
    if [[ "${EB_LOGIN:-0}" == "1" ]]; then
        printf '    <key>RunAtLoad</key><true/>\n    <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>'
    else
        printf '    <key>RunAtLoad</key><false/>'
    fi
}

launchctl_load() {
    local plist="$1"
    launchctl unload "$plist" 2>/dev/null || true
    launchctl load -w "$plist" 2>/dev/null
}

# The app listens on this computer only (127.0.0.1). It used to listen on every network
# interface, so anyone on the same Wi-Fi could open the login page. (Setting the first
# password from another machine already needs the setup code, so this is hardening.)
# Phones and other devices reach it through the Cloudflare or Tailscale choices below,
# which both connect to localhost.
# macOS has no panel: two small double-click launchers on the Desktop start and stop the app (and its memory store).
_mac_write_launchers() {
    local d="$HOME/Desktop" p="${LAUNCHD_PREFIX}"
    mkdir -p "$d" 2>/dev/null || return 0
    cat > "$d/Echo Bloom.command" << LAUNCH
#!/bin/bash
# Starts Echo Bloom and opens it in your browser. It does not start by itself when you sign in.
uid=\$(id -u)
for n in vault app; do
    launchctl kickstart "gui/\$uid/${p}.\$n" 2>/dev/null || launchctl load -w "\$HOME/Library/LaunchAgents/${p}.\$n.plist" 2>/dev/null
done
for i in \$(seq 1 30); do
    curl -fsS -o /dev/null --max-time 2 "http://localhost:${PORT}/login" 2>/dev/null && break
    sleep 1
done
open "http://localhost:${PORT}"
LAUNCH
    cat > "$d/Stop Echo Bloom.command" << LAUNCH
#!/bin/bash
# Stops Echo Bloom and its memory store. Nothing is deleted.
for n in app vault; do launchctl stop "${p}.\$n" 2>/dev/null; done
LAUNCH
    chmod +x "$d/Echo Bloom.command" "$d/Stop Echo Bloom.command" 2>/dev/null || true
}

install_service() {
    if [[ "$IS_MACOS" == "true" ]]; then
        mkdir -p "$LAUNCHD_DIR" "$LAUNCHD_LOG_DIR"
        local plist="$LAUNCHD_DIR/${LAUNCHD_PREFIX}.app.plist"
        cat > "$plist" << PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>${LAUNCHD_PREFIX}.app</string>
    <key>WorkingDirectory</key><string>${APP_DIR}</string>
    <key>ProgramArguments</key>
    <array>
        <string>$(_real_python)</string>
        <string>-m</string><string>uvicorn</string>
        <string>main:app</string>
        <string>--host</string><string>127.0.0.1</string>
        <string>--port</string><string>${PORT}</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict><key>PYTHONUNBUFFERED</key><string>1</string><key>PATH</key><string>${LAUNCHD_PATH}</string></dict>
$(_mac_login_xml)
    <key>ThrottleInterval</key><integer>5</integer>
    <key>StandardOutPath</key><string>${LAUNCHD_LOG_DIR}/app.log</string>
    <key>StandardErrorPath</key><string>${LAUNCHD_LOG_DIR}/app.log</string>
</dict>
</plist>
PLIST
        if launchctl_load "$plist"; then
            if [[ "${EB_LOGIN:-0}" == "1" ]]; then
                ok "Echo Bloom is running, and starts when you sign in (Settings → Advanced → Start at login)."
            else
                # Loaded, not started (no RunAtLoad): start it once now so the person can finish setup and name their AI.
                launchctl kickstart "gui/$(id -u)/${LAUNCHD_PREFIX}.app" 2>/dev/null || true
                ok "Echo Bloom is running now. It does not start by itself when you sign in; the Echo Bloom launcher on your Desktop starts it."
            fi
        else
            warn "launchd load failed — app will need to be started manually."
        fi
        _mac_write_launchers
        return
    fi

    local service_dir="$HOME/.config/systemd/user"
    mkdir -p "$service_dir"

    cat > "$service_dir/${SERVICE_NAME}.service" << EOF
[Unit]
Description=Echo Bloom — local AI lifecycle manager
After=network.target echo_bloom_vault.service
# The memory store comes up with the app (and goes down with it: see PartOf in its own unit).
Wants=echo_bloom_vault.service

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
ExecStart=$(command -v python3) -m uvicorn main:app --host 127.0.0.1 --port ${PORT}
Restart=on-failure
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
EOF

    if command -v systemctl &>/dev/null; then
        systemctl --user daemon-reload 2>/dev/null || true
        # Start at login is a choice (EB_LOGIN, decided once above): off for a new install, kept for one that
        # already had it. Either way the app is STARTED now, once, so the person can finish setup and name their AI.
        # No linger either: the app only needs to run while its owner is signed in.
        if [[ "${EB_LOGIN:-0}" == "1" ]]; then
            systemctl --user enable "${SERVICE_NAME}" 2>/dev/null || true
        else
            systemctl --user disable "${SERVICE_NAME}" 2>/dev/null || true
        fi
        if systemctl --user restart "${SERVICE_NAME}" 2>/dev/null; then
            if [[ "${EB_LOGIN:-0}" == "1" ]]; then
                ok "Echo Bloom is running, and starts when you sign in (Settings → Advanced → Start at login)."
            else
                ok "Echo Bloom is running now. It does not start by itself when you sign in; the Echo Bloom icon starts it."
            fi
        else
            warn "systemd could not start the app. Start it by hand with: systemctl --user start ${SERVICE_NAME}"
        fi
    else
        warn "systemd not available. Start manually: cd $APP_DIR && uvicorn main:app --host 127.0.0.1 --port $PORT"
    fi
}

# GNU timeout is not on stock macOS. gtimeout is coreutils via brew.
_run_timeout() {
    local secs=$1; shift
    if command -v timeout &>/dev/null; then
        timeout "$secs" "$@"
        return $?
    fi
    if command -v gtimeout &>/dev/null; then
        gtimeout "$secs" "$@"
        return $?
    fi
    "$@" &
    local pid=$! n=0
    while kill -0 "$pid" 2>/dev/null; do
        sleep 1
        n=$((n + 1))
        if [[ $n -ge $secs ]]; then
            kill "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
            return 124
        fi
    done
    wait "$pid"
}

# ── Naming ritual ─────────────────────────────────────────────────────────────
# Returns result in RITUAL_NAME, RITUAL_PRONOUN, RITUAL_DESC
RITUAL_NAME=""
RITUAL_PRONOUN="they"
RITUAL_DESC=""

run_naming_ritual() {
    local model=$1
    local ritual_script="$APP_DIR/scripts/naming_ritual.py"

    # Skip automated ritual if script or requests module is missing
    if [[ ! -f "$ritual_script" ]] || ! python3 -c "import requests" &>/dev/null 2>&1; then
        _naming_manual
        return
    fi

    echo
    echo -e "${AMBER}  The model is ready. Before anything else, let's find out who's here.${NC}"
    echo -e "  Loading $model for the first time — this may take a minute or two."
    echo -e "  ${DIM}(still working — you'll see a name when it's done)${NC}"
    echo

    # The ritual has the model to itself (A15, 2026-09-24): nothing that calls
    # it is started until naming is done, and a re-run stops the old
    # install's wander here. 720s outer: 180s first contact (cold load) plus
    # four warm turns at 120s (naming_ritual.py).

    # Spinner runs in background while ritual executes
    _spin() {
        local chars='⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏' i=0
        while kill -0 "$1" 2>/dev/null; do
            tty_out "\r  ${CYAN}%s${NC}  thinking..." "${chars:$((i % ${#chars})):1}"
            sleep 0.12
            i=$((i + 1))
        done
        tty_out "\r%-40s\r" " "
    }

    local exit_code=0
    local ritual_result="/tmp/_eb_ritual_result.json"
    rm -f "$ritual_result"
    ECHO_BLOOM_RESULT_FILE="$ritual_result" \
        _run_timeout 720 python3 "$ritual_script" --model "$model" > /tmp/_eb_ritual.txt 2>&1 &
    local ritual_pid=$!
    _spin "$ritual_pid"
    wait "$ritual_pid" || exit_code=$?
    # The ritual's own output used to be read into a variable that nothing ever
    # touched, then deleted. When it failed on a customer's machine the reason
    # went with it and they got "let's set up your AI" with no explanation.
    if [[ $exit_code -ne 0 ]]; then
        {
            echo "--- naming_ritual.py failed (exit $exit_code) ---"
            cat /tmp/_eb_ritual.txt 2>/dev/null
            echo "--- end naming_ritual output ---"
        } >> "$INSTALL_LOG" 2>/dev/null || true
    fi
    rm -f /tmp/_eb_ritual.txt

    if [[ $exit_code -eq 124 ]]; then
        echo
        warn "The AI took too long to respond (model may still be loading)."
        warn "You can name your AI from inside the app after setup."
        _naming_manual
        return
    fi

    # naming_ritual.py writes JSON to $ECHO_BLOOM_RESULT_FILE. It used to print
    # a __RITUAL_RESULT__ marker on stdout; grepping for that marker meant the
    # SUCCESS path failed to match, and grep-exit-1 under pipefail killed the
    # installer at step 4 of 6 on every machine where the model answered.
    if [[ $exit_code -eq 0 && -s "$ritual_result" ]]; then
        RITUAL_NAME=$(python3 -c "import json;print(json.load(open('$ritual_result')).get('name',''))" 2>/dev/null || true)
        RITUAL_PRONOUN=$(python3 -c "import json;print(json.load(open('$ritual_result')).get('pronoun','they'))" 2>/dev/null || true)
        RITUAL_DESC=$(python3 -c "import json;print(json.load(open('$ritual_result')).get('description',''))" 2>/dev/null || true)
    fi
    rm -f "$ritual_result"

    if [[ -z "$RITUAL_NAME" ]]; then
        if [[ $exit_code -ne 0 ]]; then
            echo
            warn "The naming ritual didn't complete — details in $INSTALL_LOG"
        fi
        _naming_manual
    else
        ok "Welcome, ${RITUAL_NAME}."
    fi
}

_naming_manual() {
    # What a new install asks about its AI: a name, nothing else. (The naming ritual is an Extra and is off for new
    # installs; the pronoun can be set later in Echo Bloom. With no terminal the default is taken and said.)
    echo
    echo -e "${BOLD}  Let's set up your AI.${NC}"
    echo
    _ask RITUAL_NAME "  What do you want to call your AI? [Companion]: "
    RITUAL_NAME="${RITUAL_NAME:-Companion}"
    RITUAL_PRONOUN="${RITUAL_PRONOUN:-they}"
    ok "Welcome, ${RITUAL_NAME}."
}

# ── Deploy lifecycle scripts ───────────────────────────────────────────────────
# ── launchd equivalents of the lifecycle services (macOS) ───────────────────────
# Same rule as the systemd side: deliberately NO morning agent. morning.py
# starts the roundtable with no check for one already running — scheduling it
# at login alongside the wander agent would spawn a second full wander fleet
# every login. The wander agent is the single owner of that lifecycle.
# morning.py stays deployed for manual Wake-on-LAN use.
# Extras (quiet-watcher E1): should this run enable the units behind an Extra?
#   first install (EB_FRESH=1): no. Everything but the memory store starts off, and Settings turns it on.
#   a re-run or update: exactly what kin_config.json says; if that cannot be read, yes (as before).
# The installer never DISABLES anything: switching off is the person's, from Settings.
_x_wanted() {   # _x_wanted wander|reflection|pulse
    local out fresh=""
    [[ "${EB_FRESH:-0}" == "1" ]] && fresh="fresh"
    out=$(python3 "$APP_DIR/scripts/extras.py" wanted "$1" "$HOME/.config/kin_app/kin_config.json" $fresh 2>/dev/null) || out=""
    if [[ -z "$out" ]]; then [[ "${EB_FRESH:-0}" != "1" ]]; else [[ "$out" == "1" ]]; fi
}

# macOS: an Extra that is off keeps its plist as <label>.plist.off, unloaded (Settings renames it back and loads it).
_x_park_plist() {   # _x_park_plist PLIST
    [[ -f "$1" ]] && mv -f "$1" "$1.off" 2>/dev/null || true
}

deploy_scripts_macos() {
    local scripts_dst="$1"
    mkdir -p "$LAUNCHD_DIR" "$LAUNCHD_LOG_DIR"
    local py; py="$(_real_python)"

    # Continuous services: wander, pulse, vault. Same shape — RunAtLoad,
    # restart on non-zero exit only (systemd's Restart=on-failure), a
    # throttle floor so a crash loop doesn't spin the CPU.
    # Writes the plist only. Load is separate so model-calling agents
    # (wander) can wait until after naming — Linux parity (A15, 2026-09-24).
    _write_continuous_agent() {
        local name="$1" script="$2" throttle="$3"; shift 3
        local label="${LAUNCHD_PREFIX}.${name}"
        local plist="$LAUNCHD_DIR/${label}.plist"
        local args_xml=""
        for a in "$@"; do args_xml="${args_xml}        <string>${a}</string>\n"; done
        cat > "$plist" << PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>${label}</string>
    <key>ProgramArguments</key>
    <array>
        <string>${py}</string>
        <string>-u</string>
        <string>${scripts_dst}/${script}</string>
$(printf '%b' "$args_xml")    </array>
    <key>EnvironmentVariables</key>
    <dict><key>PYTHONUNBUFFERED</key><string>1</string><key>PATH</key><string>${LAUNCHD_PATH}</string></dict>
$(if [[ "$name" == "vault" ]]; then _mac_login_xml; else printf '    <key>RunAtLoad</key><true/>\n    <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>'; fi)
    <key>ThrottleInterval</key><integer>${throttle}</integer>
    <key>StandardOutPath</key><string>${LAUNCHD_LOG_DIR}/${name}.log</string>
    <key>StandardErrorPath</key><string>${LAUNCHD_LOG_DIR}/${name}.log</string>
</dict>
</plist>
PLIST
    }

    local wander_plist="$LAUNCHD_DIR/${LAUNCHD_PREFIX}.wander.plist"
    local pulse_plist="$LAUNCHD_DIR/${LAUNCHD_PREFIX}.pulse.plist"
    local vault_plist="$LAUNCHD_DIR/${LAUNCHD_PREFIX}.vault.plist"
    local bt_label="${LAUNCHD_PREFIX}.bedtime"
    local bt_plist="$LAUNCHD_DIR/${bt_label}.plist"
    local rf_label="${LAUNCHD_PREFIX}.reflect"
    local rf_plist="$LAUNCHD_DIR/${rf_label}.plist"

    _write_continuous_agent "wander" "roundtable.py" 15 --interval 30
    _write_continuous_agent "pulse"  "pulse.py"       30
    _write_continuous_agent "vault"  "vault_server.py" 10 --port 8765

    # Bedtime: fixed daily time, no KeepAlive — this is systemd's oneshot,
    # StartCalendarInterval is the direct launchd equivalent of OnCalendar.
    cat > "$bt_plist" << PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>${bt_label}</string>
    <key>ProgramArguments</key>
    <array>
        <string>${py}</string>
        <string>${scripts_dst}/bedtime.py</string>
        <string>--no-shutdown</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict><key>PYTHONUNBUFFERED</key><string>1</string><key>PATH</key><string>${LAUNCHD_PATH}</string></dict>
    <key>StartCalendarInterval</key>
    <dict><key>Hour</key><integer>21</integer><key>Minute</key><integer>30</integer></dict>
    <key>StandardOutPath</key><string>${LAUNCHD_LOG_DIR}/bedtime.log</string>
    <key>StandardErrorPath</key><string>${LAUNCHD_LOG_DIR}/bedtime.log</string>
</dict>
</plist>
PLIST

    # Reflect: systemd runs this 20min after boot, then every 3h
    # (OnBootSec=20min, OnUnitActiveSec=3h). launchd's StartInterval has no
    # separate "first delay" — it fires at load and every N seconds after.
    # Known, accepted difference for v1: first reflect run happens at login
    # instead of 20 minutes after. Not worth a wrapper script to fix yet.
    # Loaded after naming (with wander/bedtime), not here: StartInterval
    # fires on load and would compete for the model during the ritual.
    cat > "$rf_plist" << PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>${rf_label}</string>
    <key>ProgramArguments</key>
    <array>
        <string>${py}</string>
        <string>${scripts_dst}/reflect.py</string>
        <string>--once</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict><key>PYTHONUNBUFFERED</key><string>1</string><key>PATH</key><string>${LAUNCHD_PATH}</string></dict>
    <key>StartInterval</key><integer>10800</integer>
    <key>StandardOutPath</key><string>${LAUNCHD_LOG_DIR}/reflect.log</string>
    <key>StandardErrorPath</key><string>${LAUNCHD_LOG_DIR}/reflect.log</string>
</dict>
</plist>
PLIST

    # A re-run: the old install's wander (and reflect) are still going and
    # the new ritual queues behind them. Stopped until naming is done —
    # same as Linux systemctl stop echo_bloom_wander echo_bloom_reflect.
    launchctl unload "$wander_plist" 2>/dev/null || true
    launchctl unload "$rf_plist" 2>/dev/null || true

    # Vault and pulse do not call the chat model; start them now.
    # Wander, bedtime, and reflect are written above and STARTED after
    # naming (with seed_config), matching deploy_scripts on Linux.
    launchctl_load "$vault_plist" && ok "vault running as a launchd agent." \
        || warn "vault launchd load failed."
    # Not set to start at login: loading it does not start it, so start it now (the app's launcher starts it later).
    [[ "${EB_LOGIN:-0}" == "1" ]] || launchctl kickstart "gui/$(id -u)/${LAUNCHD_PREFIX}.vault" 2>/dev/null || true
    if _x_wanted pulse; then
        launchctl_load "$pulse_plist" && ok "pulse running as a launchd agent." \
            || warn "pulse launchd load failed."
    else
        launchctl unload "$pulse_plist" 2>/dev/null || true
        _x_park_plist "$pulse_plist"
    fi
    if ! _x_wanted wander; then _x_park_plist "$wander_plist"; fi
    if ! _x_wanted reflection; then _x_park_plist "$bt_plist"; _x_park_plist "$rf_plist"; fi
    ok "Memory store running. Wandering, the machine pulse and the nightly note stay off until you turn them on in Settings."
}

deploy_scripts() {
    local scripts_src="$APP_DIR/scripts"
    local scripts_dst="$HOME/.local/share/echo_bloom/scripts"
    mkdir -p "$scripts_dst"

    if [[ -d "$scripts_src" ]]; then
        cp -r "$scripts_src"/. "$scripts_dst/"
        # roundtable.py imports kin_presence, which lives at the repo root
        # beside main.py, not in scripts/ — so copying scripts/ alone ships a
        # roundtable that cannot start. Every install had this.
        # Plain `if`, not `[[ ]] && cp` -- set -e tolerates both here, but the
        # tested-command exemption is subtle enough that it should not be what
        # stands between a customer and a working install.
        for shared in kin_presence.py license.py; do
            if [[ -f "$APP_DIR/$shared" ]]; then
                cp "$APP_DIR/$shared" "$scripts_dst/"
            fi
        done
        chmod +x "$scripts_dst"/*.py 2>/dev/null || true

        # "deployed" used to print whether or not any of it could run, which is
        # exactly how a roundtable that could not import its own module got
        # reported as a successful install. deploy.sh gained this check on
        # 2026-08-21; the customer install path -- the one that matters -- did
        # not get it until now. Resolve the imports before claiming anything.
        if [[ -f "$APP_DIR/verify_deploy.py" ]] && command -v python3 &>/dev/null; then
            local _vd
            if _vd="$(python3 "$APP_DIR/verify_deploy.py" "$scripts_dst" --require license,kin_presence 2>&1)"; then
                ok "Lifecycle scripts deployed to $scripts_dst"
            else
                warn "Lifecycle scripts were copied but cannot start:"
                printf '%s\n' "$_vd" | sed 's/^/    /'
                warn "Wandering and the nightly ritual will not run until this is fixed."
                DEPLOY_BROKEN=1
            fi
        else
            ok "Lifecycle scripts copied to $scripts_dst (not verified)"
        fi
    else
        warn "Scripts directory not found — lifecycle scripts not deployed."
        return
    fi

    if [[ "$IS_MACOS" == "true" ]]; then
        deploy_scripts_macos "$scripts_dst"
        return
    fi

    # Install systemd services for wander roundtable, bedtime, pulse, vault,
    # reflect. Deliberately NO morning.service: morning.py starts the
    # roundtable with no check for one already running, so scheduling it at
    # boot alongside echo_bloom_wander would spawn a second full wander fleet
    # every single boot — the duplicate-fleet bug, rebuilt. echo_bloom_wander
    # is the single owner of the wander lifecycle. morning.py stays deployed
    # for manual Wake-on-LAN use.
    local svc_dir="$HOME/.config/systemd/user"
    mkdir -p "$svc_dir"

    # Roundtable (wander) service
    cat > "$svc_dir/echo_bloom_wander.service" << SVCEOF
[Unit]
Description=Echo Bloom — Wander Roundtable
After=network.target

[Service]
Type=simple
ExecStart=$(command -v python3) -u ${scripts_dst}/roundtable.py --interval 30
Restart=on-failure
RestartSec=15
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
SVCEOF

    # Bedtime timer (9:30pm daily)
    cat > "$svc_dir/echo_bloom_bedtime.service" << SVCEOF
[Unit]
Description=Echo Bloom — Bedtime Ritual

[Service]
Type=oneshot
ExecStart=$(command -v python3) ${scripts_dst}/bedtime.py --no-shutdown
Environment=PYTHONUNBUFFERED=1
SVCEOF

    cat > "$svc_dir/echo_bloom_bedtime.timer" << SVCEOF
[Unit]
Description=Echo Bloom — Bedtime (9:30pm daily)

[Timer]
OnCalendar=*-*-* 21:30:00
# NOT Persistent. This ritual is about a time of day, so a missed 21:30 must
# not fire as a boot catch-up -- that pauses the wanders and sends the goodnight
# note at whatever hour the machine happens to come back.
Persistent=false

[Install]
WantedBy=timers.target
SVCEOF

    # Pulse heartbeat (every 5 min)
    cat > "$svc_dir/echo_bloom_pulse.service" << SVCEOF
[Unit]
Description=Echo Bloom — Heartbeat
After=network.target

[Service]
Type=simple
ExecStart=$(command -v python3) -u ${scripts_dst}/pulse.py
Restart=on-failure
RestartSec=30
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
SVCEOF

    # Vault server service
    cat > "$svc_dir/echo_bloom_vault.service" << SVCEOF
[Unit]
Description=Echo Bloom — Vault Server
After=network.target
# Starts with the app (the app's unit Wants it) and stops when the app is stopped.
PartOf=echo_bloom.service

[Service]
Type=simple
ExecStart=$(command -v python3) -u ${scripts_dst}/vault_server.py --port 8765
Restart=on-failure
RestartSec=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
SVCEOF

    # Reflection — turns the pulse heartbeats into a few plain sentences the
    # Kin can actually remember. Nothing ever ran this, so the "what's been
    # happening here lately" memory source was empty on every install while
    # heartbeats piled up unread.
    cat > "$svc_dir/echo_bloom_reflect.service" << SVCEOF
[Unit]
Description=Echo Bloom — Reflection

[Service]
Type=oneshot
ExecStart=$(command -v python3) ${scripts_dst}/reflect.py --once
Environment=PYTHONUNBUFFERED=1
SVCEOF

    cat > "$svc_dir/echo_bloom_reflect.timer" << SVCEOF
[Unit]
Description=Echo Bloom — Reflection (every 3 hours)

[Timer]
OnBootSec=20min
OnUnitActiveSec=3h
Persistent=true

[Install]
WantedBy=timers.target
SVCEOF

    if command -v systemctl &>/dev/null; then
        systemctl --user daemon-reload 2>/dev/null || true
        # An earlier install's units can still be marked failed (Don's A15,
        # 2026-09-24, from an August install); that state outlives the new
        # unit files and reads as "broken" in systemctl status.
        systemctl --user reset-failed 'echo_bloom*' 2>/dev/null || true
        if [[ "${EB_LOGIN:-0}" == "1" ]]; then
            systemctl --user enable echo_bloom_vault   2>/dev/null || true
        else
            systemctl --user disable echo_bloom_vault  2>/dev/null || true
        fi
        systemctl --user start  echo_bloom_vault   2>/dev/null || true
        if _x_wanted pulse; then
            systemctl --user enable echo_bloom_pulse   2>/dev/null || true
            systemctl --user start  echo_bloom_pulse   2>/dev/null || true
        fi
        # Enabled here, STARTED after naming (with wander, below main's
        # seed_config): reflect's OnBootSec=20min has long passed on a box
        # that's been up, so starting its timer fires it at once, and it
        # calls the model while the naming ritual needs it (A15, 2026-09-24).
        if _x_wanted reflection; then
            systemctl --user enable echo_bloom_bedtime.timer 2>/dev/null || true
            systemctl --user enable echo_bloom_reflect.timer 2>/dev/null || true
        fi
        # A re-run: the old install's wander is still going and the new
        # ritual queued behind it. Stopped until naming is done.
        systemctl --user stop echo_bloom_wander echo_bloom_reflect.service 2>/dev/null || true
        # Wandering is the feature this product is named around, and nothing
        # here ever enabled it — the unit was written and left cold, with a
        # single info line telling the customer to run a command by hand.
        # Enable it now so it comes up at every boot; it is STARTED after
        # seed_config, because roundtable.py exits immediately (and cleanly,
        # so Restart=on-failure will not retry) when no Kin exists yet.
        if _x_wanted wander; then
            systemctl --user enable echo_bloom_wander  2>/dev/null || true
        fi
        ok "Memory store scheduled. Wandering, the machine pulse and the nightly note stay off until you turn them on in Settings (a re-run keeps whatever you had)."
    fi

    # Desktop control panel + launcher
    local panel_src="$APP_DIR/echo_bloom_panel.py"
    local desktop_dir="$HOME/Desktop"
    local icon_dir="$HOME/.local/share/icons"
    mkdir -p "$icon_dir"
    # Headless and server installs have no ~/Desktop — xdg-user-dirs only
    # creates it in a graphical login. cp into a missing dir killed the script
    # under set -e after deps but before the password and service.
    mkdir -p "$desktop_dir" 2>/dev/null || true

    if [[ -f "$panel_src" ]]; then
        cp "$panel_src" "$desktop_dir/echo_bloom_panel.py"
        chmod +x "$desktop_dir/echo_bloom_panel.py"

        # Install icon from app static files
        local icon_dest="$icon_dir/hicolor/512x512/apps/echo-bloom.png"
        mkdir -p "$(dirname "$icon_dest")"
        if [[ -f "$APP_DIR/static/icons/icon-512.png" ]]; then
            cp "$APP_DIR/static/icons/icon-512.png" "$icon_dest"
            gtk-update-icon-cache "$icon_dir/hicolor" 2>/dev/null || true
        fi

        # .desktop launcher
        cat > "$desktop_dir/EchoBloom.desktop" << DESKEOF
[Desktop Entry]
Version=1.0
Type=Application
Name=Echo Bloom
Comment=Local AI lifecycle manager — control panel
Exec=$(command -v python3) $desktop_dir/echo_bloom_panel.py
Icon=echo-bloom
Terminal=false
Categories=Utility;
StartupNotify=false
DESKEOF
        chmod +x "$desktop_dir/EchoBloom.desktop"

        # Register with the application launcher
        local app_dir="$HOME/.local/share/applications"
        mkdir -p "$app_dir"
        cp "$desktop_dir/EchoBloom.desktop" "$app_dir/"
        update-desktop-database "$app_dir" 2>/dev/null || true

        # Tkinter needs the system Tcl/Tk library — install if missing
        if ! python3 -c 'import _tkinter' &>/dev/null 2>&1; then
            info "Installing Tcl/Tk for the control panel..."
            if command -v pacman &>/dev/null; then
                sudo pacman -S --noconfirm tk 2>/dev/null || true
            elif command -v apt-get &>/dev/null; then
                sudo apt-get install -y python3-tk 2>/dev/null || true
            elif command -v dnf &>/dev/null; then
                sudo dnf install -y python3-tkinter 2>/dev/null || true
            fi
        fi

        ok "Desktop control panel installed."
    else
        warn "echo_bloom_panel.py not found in repo — skipping desktop panel."
    fi
}

# ── Download a voice so the Kin can actually speak ───────────────────────────
# piper is a text-to-speech engine with no voice of its own; without a model
# file it produces nothing. Nothing used to fetch one, so speech was installed
# but mute, and the app could only say "no voice found".
install_voice() {
    local voice_dir="$HOME/piper"
    mkdir -p "$voice_dir"
    if compgen -G "$voice_dir/*.onnx" > /dev/null 2>&1; then
        ok "Voice already installed."
        return 0
    fi
    info "Downloading a voice (about 60MB)..."
    if python3 -m piper.download_voices en_US-kristin-medium \
            --data-dir "$voice_dir" >/dev/null 2>&1; then
        ok "Voice installed: en_US-kristin-medium"
    else
        warn "Could not download a voice — speech output will be unavailable."
        echo "  Add one later from the voice dropdown in the app, or run:"
        echo "    python3 -m piper.download_voices en_US-kristin-medium --data-dir $voice_dir"
    fi
    return 0
}

# ── Save first model to kin_config if none exists ─────────────────────────────
seed_config() {
    local model=$1
    local kin_name="${2:-Companion}"
    local kin_pronoun="${3:-they}"
    local kin_desc="${4:-}"
    local config_dir="$HOME/.config/kin_app"
    mkdir -p "$config_dir"

    # A re-run used to walk the customer through hardware detection, model
    # selection and a multi-gigabyte pull, then return here and silently keep
    # the old model. They downloaded 20GB and nothing changed. Ask instead —
    # and only touch the model field, so core memories and everything else the
    # Kin has accumulated since install survive.
    if [[ -f "$config_dir/kin_config.json" ]]; then
        local _cur_model
        _cur_model=$(python3 -c "
import json,sys
try:
    k=json.load(open(sys.argv[1])).get('kin') or []
    print(k[0].get('model','') if k else '')
except Exception:
    print('')" "$config_dir/kin_config.json" 2>/dev/null || true)

        if [[ -z "$_cur_model" ]]; then
            # File exists but no Kin model is set (empty kin list, or a
            # half-written config). This run just named a Kin — write it
            # without wiping anything else in the file. The old "leaving it
            # alone" path discarded the ritual and reported [ok].
            warn "A config file exists but no Kin model is set — writing this run's Kin."
            python3 - "$config_dir/kin_config.json" "$kin_name" "$model" "$kin_pronoun" "$kin_desc" << 'PYEOF' \
                || die "Could not write kin_config.json"
import json, os, sys, tempfile
path, kin_name, model, pronoun, desc = sys.argv[1:6]
try:
    cfg = json.load(open(path))
except Exception:
    cfg = {}
kin_entry = {"name": kin_name, "host": "http://localhost:11434",
             "model": model, "node": "Local", "color": "#4fc3f7",
             "pronoun": pronoun, "db": "", "space": ""}
desc = (desc or "").strip()
if desc:
    kin_entry["description"] = desc
    kin_entry["core_memories"] = [desc]
kin = cfg.get("kin") or []
if kin:
    k0 = kin[0]
    if not k0.get("model"):
        k0["model"] = model
    if not k0.get("name"):
        k0["name"] = kin_name
    if pronoun and not k0.get("pronoun"):
        k0["pronoun"] = pronoun
    if desc and not k0.get("core_memories"):
        k0["description"] = desc
        k0["core_memories"] = [desc]
    cfg["kin"] = kin
else:
    cfg["kin"] = [kin_entry]
if not cfg.get("nodes"):
    cfg["nodes"] = [{"name": "Local", "ip": "localhost",
                     "ollama_port": 11434, "role": "primary"}]
if "vault_url" not in cfg:
    cfg["vault_url"] = "http://localhost:8765"
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".")
with os.fdopen(fd, "w") as f:
    json.dump(cfg, f, indent=2)
os.replace(tmp, path)
PYEOF
            ok "Config updated: ${kin_name} on ${model}."
            return
        fi
        if [[ "$_cur_model" == "$model" ]]; then
            ok "Kin config already exists — already on ${model}."
            return
        fi

        echo
        warn "An AI already exists here, thinking with ${_cur_model}."
        _ask _switch "  Switch it to ${model}? [y/N] "
        if [[ ! "${_switch:-N}" =~ ^[Yy] ]]; then
            ok "Left as-is — still on ${_cur_model}."
            return
        fi
        python3 - "$config_dir/kin_config.json" "$model" << 'PYEOF' \
            || die "Could not update kin_config.json"
import json, os, sys, tempfile
path, model = sys.argv[1:3]
cfg = json.load(open(path))
kin = cfg.get("kin") or []
if kin:
    kin[0]["model"] = model
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".")
with os.fdopen(fd, "w") as f:
    json.dump(cfg, f, indent=2)
os.replace(tmp, path)
PYEOF
        ok "Switched to ${model}. Everything else kept."
        return
    fi

    # Built by python, not a heredoc: a Kin name containing a quote or
    # backslash produced invalid JSON, and the app then started with an empty
    # config — the user's Kin simply did not exist.
    # The description is what the Kin said about itself during the ritual. It
    # used to be parsed and then dropped on the floor. It goes in as the first
    # core memory, because core memories are the always-injected identity
    # anchor and this is the one thing in the whole install the Kin authored.
    python3 - "$config_dir/kin_config.json" "$kin_name" "$model" "$kin_pronoun" "$kin_desc" << 'PYEOF' \
        || die "Could not write kin_config.json"
import json, sys
path, kin_name, model, pronoun, desc = sys.argv[1:6]
kin = {"name": kin_name, "host": "http://localhost:11434",
       "model": model, "node": "Local", "color": "#4fc3f7",
       "pronoun": pronoun, "db": "", "space": ""}
desc = (desc or "").strip()
if desc:
    kin["description"]    = desc
    kin["core_memories"]  = [desc]
json.dump({
    "nodes": [{"name": "Local", "ip": "localhost",
               "ollama_port": 11434, "role": "primary"}],
    "kin": [kin],
    "owner": {"name": "", "email": "", "gmail_pass": ""},
    "vault_url": "http://localhost:8765",
}, open(path, "w"), indent=2)
PYEOF
    ok "Config written: ${kin_name} on ${model} (${config_dir}/kin_config.json)"
    info "Add more AIs anytime via /onboard in the app."
}

# ── Setup code notice ─────────────────────────────────────────────────────────
# The app requires a setup code for any NON-LOCAL attempt to set the first
# password. Both remote-access options below publish the app before a password
# exists, and the app only prints the code to its own stdout (the journal) —
# nowhere a customer would look. Without this notice a user who opens the
# tunnel URL cannot set a password at all.
announce_setup_code() {
    local cfg="$HOME/.config/kin_app/config.json"
    # Match the app's own definition of "configured": the hash, not the file.
    if grep -q '"password_hash"' "$cfg" 2>/dev/null; then
        return
    fi
    local tok_file="$HOME/.config/kin_app/setup_token"
    local tok=""
    [[ -f "$tok_file" ]] && tok=$(tr -d '[:space:]' < "$tok_file" 2>/dev/null || true)
    if [[ -z "$tok" ]]; then
        tok=$(python3 -c "import secrets;print(secrets.token_hex(6).upper())" 2>/dev/null || true)
        if [[ -n "$tok" ]]; then
            mkdir -p "$(dirname "$tok_file")"
            printf '%s' "$tok" > "$tok_file" && chmod 600 "$tok_file" 2>/dev/null || true
        fi
    fi
    [[ -z "$tok" ]] && return
    echo
    echo -e "${AMBER}${BOLD}  Setting your password from another device? You'll need this code:${NC}"
    echo -e "${AMBER}${BOLD}      ${tok}${NC}"
    echo "  Only needed when you're NOT on this machine. It stops a stranger"
    echo "  from claiming your install first. It disappears once you set a password."
    echo -e "  ${DIM}(also saved at ${tok_file})${NC}"
}

# ── Open browser ──────────────────────────────────────────────────────────────
open_browser() {
    local url="http://localhost:$PORT"
    if [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
        info "Opening $url ..."
        sleep 2
        if command -v xdg-open &>/dev/null; then
            xdg-open "$url" &
        elif command -v open &>/dev/null; then
            open "$url" &
        fi
    fi
}

# ── Remote access setup ───────────────────────────────────────────────────────

# ── Is this dashboard already on the internet? ───────────────────────────────
# Don's A15 (2026-09-24): an old install had left cloudflared.service running
# a public tunnel to :8090, and choosing "Skip" said nothing about it. Tell
# the customer and give them the command; never stop it for them.
report_existing_tunnel() {
    local unit found=false
    if command -v systemctl &>/dev/null; then
        for unit in $(systemctl --user list-units --type=service --state=active \
                        --no-legend --plain 'cloudflared*' 2>/dev/null | awk '{print $1}'); do
            if systemctl --user cat "$unit" 2>/dev/null \
                    | grep -qE "(localhost|127\.0\.0\.1):${PORT}([^0-9]|$)"; then
                warn "A Cloudflare tunnel is already putting this dashboard on the internet ($unit)."
                echo "  Stop it with: systemctl --user disable --now $unit"
                found=true
            fi
        done
    fi
    $found && return 0
    # Not a unit: a cloudflared started by hand. -x matches the process name
    # exactly; pgrep -f would match its own command line.
    local line
    while IFS= read -r line; do
        [[ "$line" =~ (localhost|127\.0\.0\.1):${PORT}([^0-9]|$) ]] || continue
        warn "A Cloudflare tunnel is already putting this dashboard on the internet (cloudflared, PID ${line%% *})."
        echo "  Stop it with: kill ${line%% *}"
    done < <(pgrep -a -x cloudflared 2>/dev/null)
    return 0
}

setup_remote_access() {
    local choice

    if $HAS_WHIPTAIL; then
        choice=$(whiptail --title " Echo Bloom — Remote Access " \
            --menu "How do you want to reach your AI from anywhere?\n\nAll options are free. Pick what fits.\nUse the arrow keys to move, Enter to choose (typing a number does not select it)." \
            21 72 4 \
            "1" "Cloudflare  — Instant public URL. No account needed. Ready in 30 sec." \
            "2" "Tailscale   — Private. Your devices only, no public URL." \
            "3" "Skip        — Set this up later." \
            3>&1 1>/dev/tty 2>&3 <"$(_tty_src)") || choice="3"
    else
        echo "  How do you want to reach your AI from anywhere?"
        echo
        echo "  1) Cloudflare  — Instant public URL. No account needed. Ready in 30 sec."
        echo "  2) Tailscale   — Private. Your devices only, no public URL."
        echo "  3) Skip        — Set this up later."
        echo
        _ask choice "  Enter 1, 2, or 3: "
    fi

    case "$choice" in
        1) setup_cloudflare ;;
        2) setup_tailscale ;;
        *) warn "Skipping remote access. Run the installer again to add it later."
           report_existing_tunnel ;;
    esac
}

# ── Tailscale ─────────────────────────────────────────────────────────────────

setup_tailscale() {
    info "Setting up Tailscale (private mesh VPN)..."

    # Install
    if ! command -v tailscale &>/dev/null; then
        if command -v pacman &>/dev/null; then
            sudo pacman -S --noconfirm tailscale 2>/dev/null || \
                die "Could not install tailscale. Install manually: https://tailscale.com/download"
        elif command -v apt-get &>/dev/null; then
            curl -fsSL https://tailscale.com/install.sh | sh || \
                die "Tailscale install failed."
        elif command -v dnf &>/dev/null; then
            sudo dnf install -y tailscale 2>/dev/null || \
                die "Could not install tailscale."
        else
            die "Could not detect package manager. Install Tailscale manually: https://tailscale.com/download"
        fi
    fi

    sudo systemctl enable --now tailscaled 2>/dev/null || true
    ok "Tailscale installed."

    echo
    echo -e "${AMBER}  Next: authenticate this machine with Tailscale.${NC}"
    echo "  Running 'tailscale up' — it will print a URL to visit."
    echo "  Open that URL in any browser on any device to approve this machine."
    echo

    # Run tailscale up — it prints the auth URL itself; 2-min timeout.
    # Needs sudo: tailscaled runs as root and a plain user gets "Access denied"
    # with no auth URL, which made this whole option a dead end.
    local ts_exit=0
    timeout 120 sudo tailscale up --timeout=0 2>&1 || ts_exit=$?

    if [[ $ts_exit -eq 124 ]]; then
        warn "Tailscale auth timed out. To finish later, run: sudo tailscale up"
        return
    fi

    local ts_ip
    ts_ip=$(tailscale ip -4 2>/dev/null || echo "")

    if [[ -z "$ts_ip" ]]; then
        warn "Tailscale not authenticated yet. Run 'sudo tailscale up' to finish."
        return
    fi

    ok "Tailscale connected.  IP: ${ts_ip}"

    # The app listens on this computer only, so Tailscale has to carry the traffic in:
    # "tailscale serve" listens on the tailnet address and forwards to localhost. Only
    # devices signed in to your Tailscale account can reach it. It passes the request on
    # through a proxy, so the app treats it as a remote visit and asks for the setup code.
    if ! sudo tailscale serve --bg --http="${PORT}" "http://127.0.0.1:${PORT}" >/dev/null 2>&1; then
        warn "Could not share Echo Bloom on your Tailscale network."
        echo "  Run this once, then try the address below:"
        echo -e "  ${BOLD}sudo tailscale serve --bg --http=${PORT} http://127.0.0.1:${PORT}${NC}"
    fi
    echo
    echo -e "${GREEN}${BOLD}  Your AI is now reachable on your Tailscale network.${NC}"
    echo
    echo "  1. Install the Tailscale app on your phone (free, iOS + Android)"
    echo "  2. Sign in with the same account"
    echo "  3. Open: http://${ts_ip}:${PORT}"
    echo
    echo "  Your Tailscale IP is permanent — it never changes."
    announce_setup_code
}

# ── Cloudflare Tunnel ─────────────────────────────────────────────────────────

setup_cloudflare() {
    info "Setting up Cloudflare Tunnel (public HTTPS URL)..."

    # Install cloudflared
    if ! command -v cloudflared &>/dev/null && \
       ! [[ -x "$HOME/.local/bin/cloudflared" ]]; then
        local installed=false
        if command -v pacman &>/dev/null && command -v yay &>/dev/null; then
            yay -S --noconfirm cloudflared 2>/dev/null && installed=true || true
        fi
        if ! $installed; then
            _install_cloudflared_binary
        fi
    elif [[ -x "$HOME/.local/bin/cloudflared" ]]; then
        export PATH="$HOME/.local/bin:$PATH"
    fi
    ok "cloudflared installed."

    # Quick tunnel — no account, no domain, no browser auth needed
    # URL changes on restart but works instantly on any machine
    _setup_quick_tunnel
}

_install_cloudflared_binary() {
    local arch
    arch=$(uname -m)
    local url="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
    [[ "$arch" == "aarch64" ]] && url="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64"
    info "Downloading cloudflared binary..."
    mkdir -p "$HOME/.local/bin"
    curl -fsSL "$url" -o "$HOME/.local/bin/cloudflared" \
        || die "Could not download cloudflared. Check your internet connection."
    chmod +x "$HOME/.local/bin/cloudflared"
    export PATH="$HOME/.local/bin:$PATH"
}

_setup_quick_tunnel() {
    info "Starting Cloudflare quick tunnel (no account needed)..."
    cat > "$HOME/.config/systemd/user/cloudflared.service" << SVCEOF
[Unit]
Description=Cloudflare Quick Tunnel — Echo Bloom
After=network-online.target

[Service]
Type=simple
ExecStart=$(command -v cloudflared) tunnel --url http://localhost:${PORT} --no-autoupdate
Restart=on-failure
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=default.target
SVCEOF

    systemctl --user daemon-reload || true
    systemctl --user enable cloudflared || true
    systemctl --user restart cloudflared || true

    # Wait up to 30s for the tunnel URL to appear in the journal
    local tunnel_url=""
    local waited=0
    echo -n "  Waiting for tunnel URL"
    while [[ -z "$tunnel_url" && $waited -lt 30 ]]; do
        sleep 2
        waited=$((waited + 2))
        echo -n "."
        tunnel_url=$(journalctl --user -u cloudflared --no-pager -n 50 2>/dev/null \
            | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | head -1 || true)
    done
    echo

    ok "Quick tunnel running."
    echo
    if [[ -n "$tunnel_url" ]]; then
        echo -e "${GREEN}${BOLD}  Your Echo Bloom URL:${NC}"
        echo -e "${GREEN}${BOLD}  ${tunnel_url}${NC}"
        echo
        echo "  Open that URL on any device — no app needed, works in any browser."
        echo -e "${AMBER}  Note: this URL changes each time Echo Bloom restarts.${NC}"
        echo "  To get a permanent URL, visit: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/"
        announce_setup_code
    else
        echo "  Tunnel started but the URL hasn't appeared yet — give it another 30 seconds."
        echo "  Then open the Echo Bloom app and check Settings → Remote Access."
        announce_setup_code
    fi
    echo
}

# ─────────────────────────────────────────────────────────────────────────────
# UPDATE MODE
# Echo Bloom is already here: show what changed, ask once, update the files.
# No model menu, no naming, no password, no remote-access setup, no system packages.
# Your AI, its memory and its settings are not touched. Only the web app and its
# helpers are restarted, and only the ones already running; the Kin keep going
# and pick up new scripts the next time they start (so nobody is woken at night).
# ─────────────────────────────────────────────────────────────────────────────

# An install is "here" when the app is on disk and a past install left its settings behind.
_eb_find_app_dir() {
    local here
    here="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || echo "")"
    if [[ -n "$here" && -f "$here/main.py" && -d "$here/.git" ]]; then echo "$here"; return 0; fi
    if [[ -f "$APP_DIR/main.py" && -d "$APP_DIR/.git" ]]; then echo "$APP_DIR"; return 0; fi
    return 1
}
# Is the app's own service installed? (the thing that actually starts Echo)
_eb_unit_present() {
    if $IS_MACOS; then [[ -f "$HOME/Library/LaunchAgents/${LAUNCHD_PREFIX:-com.everysynthetic.echobloom}.app.plist" ]]
    else [[ -f "$HOME/.config/systemd/user/${SERVICE_NAME}.service" ]]; fi
}
# Does the app's service already come up by itself when this person signs in? Only an explicit "no" from the
# machine says no; if it cannot be read and the service file is there, it is kept as it was (never switched off
# on a guess).
_eb_login_now() {
    if $IS_MACOS; then
        grep -q '<key>RunAtLoad</key><true/>' "$HOME/Library/LaunchAgents/${LAUNCHD_PREFIX:-com.everysynthetic.echobloom}.app.plist" 2>/dev/null
        return
    fi
    command -v systemctl &>/dev/null || return 1
    local st; st="$(systemctl --user is-enabled "${SERVICE_NAME}" 2>/dev/null | head -1)"
    case "$st" in
        enabled|enabled-runtime|static|alias|linked|indirect|generated) return 0 ;;
        disabled|masked|masked-runtime|not-found) return 1 ;;
        *) _eb_unit_present ;;
    esac
}
# Decided ONCE per run (EB_LOGIN), before any unit is written, and used for the units and for the notice, so they
# can never disagree. 1 = the app starts when this person signs in; 0 = only when they start it.
_eb_login_decide() {
    local fresh=existing present=absent out
    [[ "${EB_FRESH:-0}" == "1" ]] && fresh=fresh
    _eb_login_now && present=present
    out=$(python3 "$APP_DIR/scripts/extras.py" login "$HOME/.config/kin_app/kin_config.json" "$fresh" "$present" 2>/dev/null) || out=""
    if [[ -z "$out" ]]; then   # no python answer: a first install is off, an install that already starts at login keeps doing so
        [[ "$fresh" == "existing" && "$present" == "present" ]] && out=1 || out=0
    fi
    echo "$out"
}
# How many AIs are set up (0 if the settings file is missing or unreadable)
_eb_ai_count() {
    python3 - "$HOME/.config/kin_app/kin_config.json" 2>/dev/null <<'PY' || echo 0
import json, sys
try:
    print(len([k for k in (json.load(open(sys.argv[1])).get("kin") or []) if isinstance(k, dict) and k.get("name")]))
except Exception:
    print(0)
PY
}
# none (nothing here) | unfinished (a past run stopped part-way) | complete (app, service and an AI all present)
_eb_install_state() {
    _eb_find_app_dir >/dev/null || { echo none; return; }
    if _eb_unit_present && [[ "$(_eb_ai_count)" -ge 1 ]]; then echo complete; else echo unfinished; fi
}
# Say plainly what is here, so "up to date" and "finishing" are never guesses.
_eb_state_report() {
    local d v n
    d="$(_eb_find_app_dir)" || return 0
    v="$(_eb_app_version "$d" HEAD)"; n="$(_eb_ai_count)"
    echo "  Found Echo Bloom${v:+ $v} in $d"
    if _eb_unit_present; then echo "    the app's service:     installed"; else echo "    the app's service:     MISSING"; fi
    if [[ "$n" -ge 1 ]]; then echo "    your AI's settings:    present ($n AI)"; else echo "    your AI's settings:    MISSING"; fi
}
# An install is "here" only when it finished. A folder that exists from a run that stopped part-way is not an install.
is_existing_install() {
    [[ "$(_eb_install_state)" == "complete" ]]
}

_eb_app_version() {   # version string of a revision of version.py, or "?"
    git -C "$1" show "$2:version.py" 2>/dev/null | sed -n 's/^VERSION *= *["'"'"']\([^"'"'"']*\)["'"'"'].*/\1/p' | head -1
}

# Restart only what is already running. Never start or stop the Kin's own processes.
_eb_restart_running() {
    local restarted=() u
    if command -v systemctl &>/dev/null && ! $IS_MACOS; then
        for u in "$SERVICE_NAME" echo_bloom_vault echo_bloom_pulse; do
            if systemctl --user is-active --quiet "$u" 2>/dev/null; then
                systemctl --user restart "$u" 2>/dev/null && restarted+=("$u") || warn "Could not restart $u. Restart it by hand if something looks off."
            fi
        done
    elif $IS_MACOS && command -v launchctl &>/dev/null; then
        for u in $(launchctl list 2>/dev/null | awk '{print $3}' | grep -E "^${LAUNCHD_PREFIX:-com.everysynthetic.echobloom}\.(app|vault|pulse)\b" || true); do
            launchctl kickstart -k "gui/$(id -u)/$u" 2>/dev/null && restarted+=("$u") || true
        done
    fi
    if (( ${#restarted[@]} )); then ok "Restarted: ${restarted[*]}"; else info "Nothing needed a restart."; fi
}

# Installs made before 1.3.6.5 started the app on every network interface. An update never
# changes that on its own, because someone may be using Echo Bloom from another device on
# purpose and an update must not cut them off. It says so and gives the one command.
_eb_service_file() {
    if $IS_MACOS; then echo "$LAUNCHD_DIR/${LAUNCHD_PREFIX}.app.plist"
    else echo "$HOME/.config/systemd/user/${SERVICE_NAME}.service"; fi
}
_eb_note_open_bind() {
    local f; f="$(_eb_service_file)"
    [[ -f "$f" ]] && grep -q '0\.0\.0\.0' "$f" || return 0
    warn "Echo Bloom here still answers to your whole network, so anyone on your Wi-Fi can open its login page."
    echo "  The update left that as it was, in case you open Echo Bloom from other devices on purpose."
    echo "  To make it answer on this computer only:  bash $0 --local-only"
    echo "  (Your phone would then use the free Cloudflare link or Tailscale from the full installer:  bash $0 --install)"
}

# --local-only: move the service file to this-computer-only, keep a copy, restart what is running.
_eb_localize_service() {
    local f; f="$(_eb_service_file)"
    if [[ ! -f "$f" ]]; then info "No Echo Bloom service file at $f, so nothing to change."; return 0; fi
    if ! grep -q '0\.0\.0\.0' "$f"; then ok "Echo Bloom already answers on this computer only."; return 0; fi
    cp -n "$f" "$f.bak-before-localhost" 2>/dev/null || true
    if $IS_MACOS; then sed -i.tmp 's#<string>0\.0\.0\.0</string>#<string>127.0.0.1</string>#' "$f" && rm -f "$f.tmp"
    else sed -i 's/--host 0\.0\.0\.0/--host 127.0.0.1/' "$f"; fi
    if grep -q '0\.0\.0\.0' "$f"; then
        warn "Could not make Echo Bloom answer on this computer only. Nothing was changed."
        return 0
    fi
    if $IS_MACOS; then launchctl_load "$f" || true
    else systemctl --user daemon-reload 2>/dev/null || true; fi
    ok "Echo Bloom now answers on this computer only."
    if command -v tailscale &>/dev/null && [[ -n "$(tailscale ip -4 2>/dev/null)" ]]; then
        echo "  If you reach it over Tailscale, run this once:  sudo tailscale serve --bg --http=${PORT} http://127.0.0.1:${PORT}"
    fi
    echo "  To put the old setting back, copy $f.bak-before-localhost over $f."
}

_eb_refresh_scripts() {   # copy the new lifecycle scripts into place; same files install copies, nothing else
    local src="$APP_DIR/scripts" dst="$HOME/.local/share/echo_bloom/scripts" shared from="${1:-}"
    [[ -d "$src" ]] || return 0
    # Keep the scripts that were running before, so the update can be undone completely.
    EB_SCRIPTS_BACKUP=""
    if [[ -n "$from" && -d "$dst" ]]; then
        EB_SCRIPTS_BACKUP="$dst.bak-$(echo "$from" | cut -c1-12)"
        [[ -e "$EB_SCRIPTS_BACKUP" ]] || cp -a "$dst" "$EB_SCRIPTS_BACKUP"
    fi
    mkdir -p "$dst"
    cp -r "$src"/. "$dst/"
    for shared in kin_presence.py license.py; do
        if [[ -f "$APP_DIR/$shared" ]]; then cp "$APP_DIR/$shared" "$dst/"; fi
    done
    chmod +x "$dst"/*.py 2>/dev/null || true
    if [[ -f "$APP_DIR/verify_deploy.py" ]] && command -v python3 &>/dev/null; then
        if python3 "$APP_DIR/verify_deploy.py" "$dst" --require license,kin_presence >/dev/null 2>&1; then
            ok "Scripts updated."
        else
            warn "Scripts were copied but one of them cannot start. Details: python3 $APP_DIR/verify_deploy.py $dst"
        fi
    else
        ok "Scripts updated."
    fi
}

update_flow() {
    APP_DIR="$(_eb_find_app_dir)"
    echo
    echo -e "${BOLD}Echo Bloom update${NC}"
    echo
    _eb_state_report
    echo
    if ! git -C "$APP_DIR" rev-parse --git-dir >/dev/null 2>&1; then
        warn "This copy of Echo Bloom was not installed with git, so it cannot update itself. Nothing was changed."
        echo "  Run the full installer instead:  bash $0 --install"
        return 1
    fi
    # Only edited Echo Bloom files block an update. Extra files and folders in the app folder (old Kin
    # folders, backups) do not: git refuses the update on its own if a new file would land on one of them.
    if [[ -n "$(git -C "$APP_DIR" status --porcelain --untracked-files=no 2>/dev/null)" ]]; then
        warn "Some Echo Bloom files in $APP_DIR were edited on this computer, so the update left everything as it was."
        echo "  Nothing was changed. To see which files:  git -C $APP_DIR status"
        return 0
    fi
    EB_UPDATING=1
    info "Checking for updates..."
    if ! git -C "$APP_DIR" fetch --quiet 2>/dev/null; then
        warn "Could not reach the update server. Nothing was changed. Check your internet and try again."
        return 1
    fi
    local up before count vnow vnew
    up="$(git -C "$APP_DIR" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null || echo "origin/main")"
    if ! git -C "$APP_DIR" rev-parse --verify --quiet "${up}^{commit}" >/dev/null; then
        warn "Could not tell where updates come from for this copy. Nothing was changed."
        echo "  Run the full installer instead:  bash $0 --install"
        return 1
    fi
    before="$(git -C "$APP_DIR" rev-parse HEAD)"
    count="$(git -C "$APP_DIR" rev-list --count "HEAD..$up" 2>/dev/null || echo 0)"
    if [[ "$count" == "0" ]]; then
        ok "Echo Bloom is up to date."
        return 0
    fi
    vnow="$(_eb_app_version "$APP_DIR" HEAD)"; vnew="$(_eb_app_version "$APP_DIR" "$up")"
    echo
    echo "  ${count} change(s) are ready${vnow:+: version $vnow}${vnew:+ to $vnew}:"
    # Never "| head" here: with more than 12 waiting, head closes the pipe, git dies of it and pipefail ends the whole
    # update without a word (found on a real install, 2026-12-30: everyone on 1.3.6.7 or older was stuck).
    git -C "$APP_DIR" log -n 12 --format='    - %s' "HEAD..$up" 2>/dev/null || true
    (( count > 12 )) && echo "    ...and $((count - 12)) more"
    echo
    echo "  Your AI, its memory and its settings are not touched."
    echo "  The app restarts for a few seconds. Your AI keeps running."
    echo
    if $EB_CHECK; then
        echo "  (--check: nothing was changed.)"
        return 0
    fi
    if ! $EB_YES; then
        local ans
        _ask ans "  Update now? [Y/n] "
        [[ "${ans:-Y}" =~ ^[Nn] ]] && { echo "  Nothing was changed."; return 0; }
    fi
    if ! git -C "$APP_DIR" merge --ff-only --quiet "$up" 2>/dev/null; then
        warn "The update could not be applied cleanly. Nothing was changed."
        return 1
    fi
    mkdir -p "$HOME/.local/share/echo_bloom"
    echo "$before" > "$HOME/.local/share/echo_bloom/last_update_from.txt"
    if ! git -C "$APP_DIR" diff --quiet "$before" HEAD -- requirements.txt 2>/dev/null; then
        info "Some libraries changed. Installing them..."
        install_deps
    fi
    _eb_refresh_scripts "$before"
    _eb_note_open_bind
    _eb_restart_running
    echo
    ok "Updated${vnew:+ to $vnew}."
    echo "  To go back:  git -C $APP_DIR reset --hard $(echo "$before" | cut -c1-12)"
    if [[ -n "${EB_SCRIPTS_BACKUP:-}" ]]; then
        echo "  The scripts from before are kept in $EB_SCRIPTS_BACKUP"
    fi
    return 0
}

if $EB_LOCAL_ONLY; then
    _eb_localize_service
    _eb_restart_running
    exit 0
fi
if $EB_WHICH; then
    if ! $EB_FORCE_INSTALL && is_existing_install; then echo update; else echo install; fi
    exit 0
fi
if ! $EB_FORCE_INSTALL; then
    case "$(_eb_install_state)" in
        complete) update_flow; exit $? ;;
        unfinished)
            echo
            warn "Your last install didn't finish, so this run will finish it."
            _eb_state_report
            echo ;;
    esac
fi

# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

banner

# Refuse a KinLife data tree before any download, sudo, or script copy.
DATA_DIR="$(echo_bloom_data_dir)"
product_line_refuse_kinlife "$DATA_DIR" || exit 1

# ── Before anything asks for a password: say what for ─────────────────────────
# The 2026-09-24 install rehearsal: a stranger got a sudo prompt with nothing
# on the page or in the terminal saying why. This is every sudo in this file
# (grep sudo), said once, up front, before preflight's first one, with a way
# out. Keep it in step: a new sudo below needs a line here and in README.md
# (tests/test_install_command.py checks the two lists name the same things).
sudo_notice() {
    echo
    echo -e "${BOLD}Before we start: when this installer asks for your password${NC}"
    echo
    echo "  Your password (sudo) is only used for these, and only if they're needed:"
    echo "   - installing missing system packages with your package manager:"
    echo "     Python 3, pip, git, curl, zstd, and Tcl/Tk for the control panel"
    echo "   - installing Ollama with its own installer from ollama.com, which"
    echo "     sets it up as a system service; and starting that service if"
    echo "     starting Ollama as you doesn't work"
    echo "   - Tailscale, only if you pick it for remote access at the end:"
    echo "     installing it, starting its service and signing in"
    echo
    echo "  Echo Bloom itself, your AI and its memory install and run as you,"
    echo "  in your home folder, never as root. Each step says what it's doing."
    echo
    _ask _sudo_ok "  Continue? [Y/n] "
    [[ "${_sudo_ok:-Y}" =~ ^[Nn] ]] && die "Stopped before anything was installed."
    return 0
}
sudo_notice

# ── Preflight — check everything, ask once, install all ───────────────────────
preflight

# ── Get the app ───────────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || echo "$HOME/echo_bloom")"
# Re-running the installer is the only update channel this product has, and on
# Linux it did not update anything: an existing app directory was accepted
# as-is and the code was never refreshed, so a customer who installed once was
# frozen at that commit forever while the page promised lifetime updates. The
# Windows installer re-extracts its zip every run, so Windows quietly had this
# and Linux did not.
update_app() {
    local dir=$1
    if [[ ! -d "$dir/.git" ]]; then
        warn "$dir is not a git checkout — cannot update it automatically."
        echo "  To get the latest version, move it aside and re-run this installer."
        return 0
    fi
    if [[ -n "$(git -C "$dir" status --porcelain 2>/dev/null)" ]]; then
        warn "You have local changes in $dir — leaving the code exactly as it is."
        echo "  Nothing was overwritten. Commit or stash them to receive updates."
        return 0
    fi
    info "Checking for updates..."
    local before after
    before=$(git -C "$dir" rev-parse HEAD 2>/dev/null || echo "")
    if git -C "$dir" pull --ff-only 2>/dev/null; then
        after=$(git -C "$dir" rev-parse HEAD 2>/dev/null || echo "")
        if [[ "$before" != "$after" ]]; then
            ok "Updated to the latest version."
        else
            ok "Already up to date."
        fi
    else
        warn "Could not update automatically — continuing with the version you have."
    fi
}

if [[ -f "$SCRIPT_DIR/main.py" ]]; then
    APP_DIR="$SCRIPT_DIR"
    ok "Using existing app directory: $APP_DIR"
    update_app "$APP_DIR"
elif [[ -d "$APP_DIR" ]] && [[ -f "$APP_DIR/main.py" ]]; then
    ok "Found app at $APP_DIR"
    update_app "$APP_DIR"
else
    info "Downloading Echo Bloom..."
    # An interrupted earlier run can leave $APP_DIR present but without
    # main.py; git clone then fails with "already exists and is not empty"
    # while the user is told to check their internet.
    if [[ -d "$APP_DIR" ]]; then
        _eb_backup="${APP_DIR}.bak.$(date +%s)"
        mv "$APP_DIR" "$_eb_backup" || die "Could not move aside the incomplete $APP_DIR — remove it and re-run."
        warn "An incomplete install was moved to $_eb_backup"
    fi
    git clone --depth 1 https://github.com/EverySynthetic/echo-bloom.git "$APP_DIR" \
        || die "Download failed into $APP_DIR. Check your internet connection and try again."
    ok "Downloaded to $APP_DIR"
fi

# Step 1 — Detect hardware + installed models
echo
echo -e "${BOLD}[ 1 / 6 ]  Detecting your hardware${NC}"
read -r VRAM GPU_COUNT GPU_LARGEST <<< "$(detect_vram)"
RAM=$(detect_ram)
AVX2=$(has_avx2)
detect_installed_models

if [[ $VRAM -gt 0 ]]; then
    if [[ ${GPU_COUNT:-1} -gt 1 ]]; then
        ok "GPUs detected: ${GPU_COUNT} cards, ${VRAM}GB total (largest single card: ${GPU_LARGEST}GB)"
        echo "  Models bigger than ${GPU_LARGEST}GB will be split across your cards."
        echo "  That works — it's just slower than the same model on one card."
    else
        ok "GPU detected: ${VRAM}GB VRAM"
    fi
else
    warn "No GPU detected — CPU inference (RAM: ${RAM}GB)"
    # nvidia-smi failing (a driver/library version mismatch after a kernel or
    # driver update is the usual cause) looks exactly like having no GPU.
    if command -v nvidia-smi &>/dev/null && ! nvidia-smi -L &>/dev/null; then
        warn "nvidia-smi is installed but not working — your GPU may not be usable yet."
        echo "  Usually a driver/library mismatch after an update. A reboot often fixes it."
        echo "  Check with: nvidia-smi"
    fi
fi
[[ "$AVX2" == "true" ]] && ok "AVX2 supported" || warn "No AVX2 — performance may be limited"

# Step 3 — Pick a model
echo
echo -e "${BOLD}[ 2 / 6 ]  Choose a model${NC}"
build_model_menu "$VRAM" "$RAM"

SELECTED_MODEL=""
if $HAS_WHIPTAIL; then
    pick_model_whiptail "$VRAM" "$RAM" || pick_model_plain "$VRAM" "$RAM"
else
    pick_model_plain "$VRAM" "$RAM"
fi

ok "Selected: $SELECTED_MODEL"

ensure_ollama_running
_ollama_warmup
pull_model "$SELECTED_MODEL"

# The embedding model. Semantic recall calls /api/embeddings with
# nomic-embed-text; nothing on any platform ever pulled it, so that call
# returned 404 forever and the Kin could never search its own memory. Small
# (~270MB) and non-fatal: a failure here costs recall, not the install.
if ! is_installed "nomic-embed-text"; then
    info "Pulling the memory model (nomic-embed-text, ~270MB)..."
    if ollama pull nomic-embed-text 2>/dev/null; then
        ok "Memory model ready."
    else
        warn "Could not pull nomic-embed-text — semantic memory search will be unavailable."
        echo "  Add it later with: ollama pull nomic-embed-text"
    fi
fi

# Step 3 — Install app
echo
echo -e "${BOLD}[ 3 / 6 ]  Installing app${NC}"
cd "$APP_DIR"
install_deps
install_voice
# A first install = no kin_config.json yet. Decided here, before anything is enabled or written.
EB_FRESH=0; [[ -f "$HOME/.config/kin_app/kin_config.json" ]] || EB_FRESH=1
# Does the app come up by itself at login? Nothing does by default (Don, 2026-12-02): it is started by the
# person, and once by this installer so they can finish setup and name their AI. An install that already
# starts at login keeps doing so until its owner switches it off (Settings, Advanced, Start at login).
EB_LOGIN="$(_eb_login_decide)"
deploy_scripts
product_line_write "$(echo_bloom_data_dir)" echo
pull_vendor_kin_diary

# Step 4 — Meet your Kin (deps are installed, so requests is available)
echo
echo -e "${BOLD}[ 4 / 6 ]  Meet your AI${NC}"
# The naming ritual is an Extra (off for a new install). A first install is just asked for a name; someone re-running
# the installer keeps the ritual only if their Extras say they use it.
if [[ "$EB_FRESH" != "1" ]] && _x_wanted naming_ritual; then
    run_naming_ritual "$SELECTED_MODEL"
else
    _naming_manual
fi
seed_config "$SELECTED_MODEL" "$RITUAL_NAME" "$RITUAL_PRONOUN" "$RITUAL_DESC"
# Extras (E1): the units above were left off on a first install, so the all-off block tells the truth.
if [[ "$EB_FRESH" == "1" ]]; then
    python3 "$APP_DIR/scripts/extras.py" fresh "$HOME/.config/kin_app/kin_config.json" >/dev/null 2>&1 || true
fi

# Now that a Kin exists, wandering has something to run. Started here rather
# than in deploy_scripts because roundtable.py exits cleanly when the config
# is empty, and a clean exit does not trip Restart=on-failure — it would have
# sat dead until the next reboot.
if command -v systemctl &>/dev/null; then
    if _x_wanted pulse; then systemctl --user restart echo_bloom_pulse  2>/dev/null || true; fi
    if _x_wanted reflection; then systemctl --user start echo_bloom_bedtime.timer echo_bloom_reflect.timer 2>/dev/null || true; fi
    if ! _x_wanted wander; then
        info "Wandering is off. ${RITUAL_NAME} answers when you talk to them; turn wandering on in Settings if you want it."
    elif systemctl --user restart echo_bloom_wander 2>/dev/null; then
        _wander_up=false
        for _w in 1 2 3 4 5; do
            if systemctl --user is-active --quiet echo_bloom_wander; then
                _wander_up=true
                break
            fi
            sleep 1
        done
        if $_wander_up; then
            ok "Wandering started — ${RITUAL_NAME} will think between visits."
        else
            warn "Wander service restarted but is not active."
            echo "  Check: systemctl --user status echo_bloom_wander --no-pager"
            echo "  Start it by hand: systemctl --user start echo_bloom_wander"
        fi
    else
        warn "Could not start wandering automatically."
        echo "  Start it by hand: systemctl --user start echo_bloom_wander"
    fi
elif [[ "$IS_MACOS" == "true" ]]; then
    # Mirror Linux: model-calling agents were written in deploy_scripts_macos
    # but not loaded. Load them now that a Kin exists. roundtable exits
    # cleanly with no Kin; a clean exit does not KeepAlive-retry.
    if _x_wanted pulse; then launchctl_load "$LAUNCHD_DIR/${LAUNCHD_PREFIX}.pulse.plist" 2>/dev/null || true; fi
    if _x_wanted reflection; then
        launchctl_load "$LAUNCHD_DIR/${LAUNCHD_PREFIX}.bedtime.plist" 2>/dev/null \
            && ok "bedtime scheduled (9:30pm daily)." \
            || warn "bedtime launchd load failed."
        launchctl_load "$LAUNCHD_DIR/${LAUNCHD_PREFIX}.reflect.plist" 2>/dev/null \
            && ok "reflect scheduled (every 3 hours)." \
            || warn "reflect launchd load failed."
    fi
    wander_label="${LAUNCHD_PREFIX}.wander"
    wander_plist="$LAUNCHD_DIR/${wander_label}.plist"
    # Prefer load (first install never had it loaded). kickstart covers a
    # re-run where the plist was already bootstrapped somehow.
    if ! _x_wanted wander; then
        info "Wandering is off. ${RITUAL_NAME} answers when you talk to them; turn wandering on in Settings if you want it."
    elif launchctl_load "$wander_plist" 2>/dev/null \
        || launchctl kickstart -k "gui/$(id -u)/${wander_label}" 2>/dev/null; then
        _wander_up=false
        for _w in 1 2 3 4 5 6; do
            _wp=$(launchctl list 2>/dev/null | awk -v l="$wander_label" '$3==l {print $1}')
            if [[ "$_wp" =~ ^[0-9]+$ ]]; then
                _wander_up=true
                break
            fi
            sleep 1
        done
        if $_wander_up; then
            ok "Wandering started — ${RITUAL_NAME} will think between visits."
        else
            warn "Wander agent is not running."
            echo "  Log: $LAUNCHD_LOG_DIR/wander.log"
            echo "  Start: launchctl load -w $wander_plist"
        fi
    else
        warn "Could not start wandering automatically."
        echo "  Start: launchctl load -w $wander_plist"
    fi
fi

# The app considers itself configured only when a password_hash exists. A
# truncated config.json used to pass this -f check, so setup.py was skipped
# while the app still showed the first-run form — and the tunnel then published
# a claimable install.
if ! grep -q '"password_hash"' "$HOME/.config/kin_app/config.json" 2>/dev/null; then
    echo
    info "One more thing — create a password for the Echo Bloom dashboard."
    echo "  This is how you log in to the web interface to talk to your AI."
    echo
    if _tty_ok; then
        python3 "$APP_DIR/setup.py" <"$(_tty_src)"
    else
        info "No terminal to ask on. Open http://localhost:${PORT:-8090} on this computer and set your password there; the first visit asks for it."
    fi
else
    ok "Password already configured."
fi

# Step 6 — Start it up
echo
echo -e "${BOLD}[ 5 / 6 ]  Launching Echo Bloom${NC}"
echo
# What actually happens, said plainly, and true on every platform because it comes from the same EB_LOGIN that
# install_service uses to enable (or not) the app's service / LaunchAgent / launcher:
#   EB_LOGIN=0 (every new install): nothing starts at login. The installer starts the app once, below, so the
#     person can finish setup and name their AI; after that the Echo Bloom icon starts it.
#   EB_LOGIN=1 (an install that already started at login keeps doing so, until switched off in Settings).
# Nothing thinks until you talk to it. Thinking while you're away is an Extra in Settings, off for a new install.
echo
if [[ "${EB_LOGIN:-0}" == "1" ]]; then
    info "Echo Bloom starts when you sign in, as it did before, and then waits. You can turn that off in Settings → Advanced → Start at login. Nothing thinks or uses the AI until you talk to it."
else
    info "Echo Bloom can run all the time if you want it to (Settings → Advanced → Start at login). By default it only runs when you start it."
    info "It is starting now so you can finish setup and name your AI. After that, the Echo Bloom icon starts it whenever you want it."
fi
info "It can also think while you're away; that is an Extra in Settings (off unless you turn it on)."
if [[ "$EB_FRESH" != "1" ]] && _x_wanted wander; then
    info "Thinking while you're away is on here, so this computer uses a little more power than when it is idle. Turn it off in Settings."
fi
echo
install_service

# Verify the app actually answers before publishing it and declaring victory.
# systemctl's failure was hidden by 2>/dev/null, so a crash-looping uvicorn
# still got a public tunnel and a "You're all set" banner.
APP_UP=false
for _try in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS --max-time 3 -o /dev/null "http://localhost:${PORT}/login" 2>/dev/null; then
        APP_UP=true
        break
    fi
    sleep 2
done
if $APP_UP; then
    ok "App is answering on port ${PORT}."
else
    warn "The app is NOT responding on port ${PORT} yet."
    if [[ "$IS_MACOS" == "true" ]]; then
        echo "  Check:  tail -n 40 $LAUNCHD_LOG_DIR/app.log"
    else
        echo "  Check what happened:  journalctl --user -u ${SERVICE_NAME} -n 40 --no-pager"
    fi
    echo "  Or start it by hand:  cd $APP_DIR && python3 -m uvicorn main:app --host 127.0.0.1 --port ${PORT}"
    echo "  Install log: $INSTALL_LOG"
fi

# The browser is deliberately NOT opened here. It used to be, and it launched
# a window that took focus while the remote-access menu below was still
# waiting for an answer in the terminal — the customer got a browser on top
# of the question they had to answer, with the installer looking finished
# while it was actually blocked on input. It opens at the very end instead.

# Step 7 — Remote access
echo
echo -e "${BOLD}[ 6 / 6 ]  Remote Access (reach your AI from anywhere)${NC}"
echo
echo "  Your AI is running on this machine. Without this step,"
echo "  you can only talk to it from this computer."
echo
if $APP_UP; then
    setup_remote_access
else
    warn "Skipping remote access — the app isn't running yet."
    report_existing_tunnel
    echo "  Fix that first, then set it up from inside the app (Remote Access card)."
fi

echo
if $APP_UP; then
    echo -e "${GREEN}${BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo -e "${GREEN}${BOLD}  You're all set. Your AI is ready.${NC}"
    echo -e "${GREEN}${BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
else
    echo -e "${AMBER}${BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo -e "${AMBER}${BOLD}  Almost — everything is installed, but the app isn't answering.${NC}"
    echo -e "${AMBER}${BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
fi
echo
echo -e "  ${BOLD}Open your browser to:${NC}  http://localhost:${PORT}"
echo "  Log in with the password you just created."
echo "  Click your AI's name to start talking."
echo
echo -e "  ${DIM}The desktop icon (Echo Bloom) will start and stop the app any time.${NC}"
echo

# Last thing that happens, on purpose: every interactive prompt is done, so
# nothing this opens can cover a question the installer is still waiting on.
# Only when the app actually answered — opening a browser onto a dead port
# tells the customer the product is broken when the real message is above.
if $APP_UP; then
    open_browser
fi
echo
