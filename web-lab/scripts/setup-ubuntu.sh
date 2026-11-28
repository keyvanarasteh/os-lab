#!/usr/bin/env bash
# Web Lab setup: ensure a Rust toolchain, then build the engine.
# Called by `./labctl web setup` and the console's "Install dependencies" action.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT/web-lab"

if ! command -v cargo >/dev/null 2>&1; then
  case "$(uname -s)" in
    Linux|Darwin)
      echo "cargo not found — installing the Rust toolchain (rustup, minimal profile)"
      curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal
      # shellcheck disable=SC1091
      . "$HOME/.cargo/env"
      ;;
    *)
      echo "cargo is required. Install Rust from https://rustup.rs, then run this setup again." >&2
      exit 1
      ;;
  esac
fi

# Linux needs the WebKitGTK and GTK development packages to build the engine.
if [ "$(uname -s)" = Linux ] && ! pkg-config --exists gtk+-3.0 webkit2gtk-4.1 2>/dev/null; then
  packages="build-essential pkg-config libwebkit2gtk-4.1-dev libgtk-3-dev"
  if command -v apt-get >/dev/null 2>&1; then
    if [ "$(id -u)" -eq 0 ]; then as_root=""
    elif [ ! -t 0 ] && command -v pkexec >/dev/null 2>&1; then as_root="pkexec"
    else as_root="sudo"
    fi
    echo "Installing: $packages"
    # shellcheck disable=SC2086
    $as_root sh -c "apt-get update && apt-get install -y $packages" || {
      echo "Package installation failed. Run: sudo apt-get install -y $packages" >&2
      exit 1
    }
  else
    echo "Install the WebKitGTK 4.1 and GTK 3 development packages with your package manager, then run this setup again." >&2
    exit 1
  fi
fi

cargo --version
echo "Building the Web Lab engine (cargo build --release)…"
(cd browser && cargo build --release)
echo "Engine built: web-lab/browser/target/release/weblab"
