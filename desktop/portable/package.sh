#!/usr/bin/env bash
# Assemble a relocatable green portable zip for one platform.
#
# Prerequisites:
#   bash desktop/portable/bootstrap-runtime.sh <plat>
#   make build-frontend   # recommended (dashboard inside wheel)
#
# Usage:
#   bash desktop/portable/package.sh                # host platform (online install)
#   bash desktop/portable/package.sh darwin-arm64
#   OCTOP_GREEN_OFFLINE=1 bash desktop/portable/package.sh   # require local wheels
#
# Layout of each zip:
#   Octop-<plat>/
#     runtime/     portable CPython
#     packages/    site-packages (uv --target, relocatable)
#     start.sh / start.bat
#     README.txt
#
# Public filename is KXCZ-portable-<plat>-<version>.zip (see portable_zip_basename).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=desktop/portable/_common.sh
source "${REPO_ROOT}/desktop/portable/_common.sh"

TEMPLATES="${REPO_ROOT}/desktop/portable/templates"
require_uv

build_octop_wheel() {
  local wheel_dir="$1"
  mkdir -p "$wheel_dir"
  # Drop previous local octop wheels so we pick the fresh build.
  find "$wheel_dir" -maxdepth 1 -type f -name 'octop-*.whl' -delete 2>/dev/null || true
  if [[ ! -f "${REPO_ROOT}/src/octop/dashboard/index.html" ]]; then
    echo "[package] WARNING: dashboard not built (src/octop/dashboard/index.html missing)." >&2
    echo "  Run: make build-frontend" >&2
  fi
  echo "[package] building octop wheel → ${wheel_dir}" >&2
  uv build --wheel --out-dir "$wheel_dir" "$REPO_ROOT" >&2
  local whl
  whl="$(ls -1 "${wheel_dir}"/octop-*.whl 2>/dev/null | sort | tail -1 || true)"
  if [[ -z "$whl" ]]; then
    echo "[package] failed to build octop-*.whl" >&2
    exit 1
  fi
  # stdout: wheel path only (captured by caller)
  echo "$whl"
}

wheel_cache_usable() {
  local wheel_dir="$1"
  local count
  count="$(find "$wheel_dir" -maxdepth 1 -type f -name '*.whl' 2>/dev/null | wc -l | tr -d ' ')"
  # Need octop + a reasonable set of deps.
  [[ "${count:-0}" -ge 10 ]] &&
    compgen -G "${wheel_dir}/uv-${GREEN_UV_VERSION}-*.whl" >/dev/null
}

# Copy pywin32 DLLs beside portable python.exe so ``import pywintypes`` works.
fix_windows_pywin32() {
  local staging="$1"
  local dll_src="${staging}/packages/pywin32_system32"
  local runtime="${staging}/runtime"
  if [[ ! -d "$dll_src" ]]; then
    echo "[package] pywin32_system32 missing under packages/ — was pywin32 installed?" >&2
    return 1
  fi
  local f
  local copied=0
  for f in "$dll_src"/pywintypes*.dll "$dll_src"/pythoncom*.dll; do
    [[ -f "$f" ]] || continue
    cp -f "$f" "$runtime/"
    copied=$((copied + 1))
  done
  if [[ "$copied" -eq 0 ]]; then
    echo "[package] no pywintypes/pythoncom DLLs found in ${dll_src}" >&2
    return 1
  fi
  echo "[package] copied ${copied} pywin32 DLL(s) → runtime/"
  return 0
}

assemble_one() {
  local plat="$1"
  local runtime="${GREEN_RUNTIMES}/${plat}"
  local wheel_dir="${GREEN_WHEELS}/${plat}"
  local staging="${GREEN_RELEASE}/KXCZ-${plat}"
  local zip_path="${GREEN_RELEASE}/$(portable_zip_basename "$plat")"
  local pyplat

  if ! pyplat="$(uv_platform "$plat")"; then
    echo "unknown platform: $plat" >&2
    exit 1
  fi

  if [[ ! -d "$runtime" ]]; then
    echo "[package] missing runtime ${runtime}" >&2
    echo "  Run: bash desktop/portable/bootstrap-runtime.sh ${plat}" >&2
    exit 1
  fi

  mkdir -p "$wheel_dir" "$GREEN_RELEASE" "$GREEN_ROOT"
  local octop_whl
  octop_whl="$(build_octop_wheel "$wheel_dir")"

  local req_file="${GREEN_ROOT}/requirements-${plat}.txt"
  echo "[package] ${plat}: exporting frozen deps → ${req_file}" >&2
  if [[ -n "${KXCZ_CLIENT_BUNDLE:-}" ]]; then
    uv export --project "$REPO_ROOT" --frozen --no-dev --extra company-skills --no-emit-project --no-hashes -o "$req_file" >/dev/null
  else
    uv export --project "$REPO_ROOT" --frozen --no-dev --no-emit-project --no-hashes -o "$req_file" >/dev/null
  fi
  # Online --target upgrades need uv to reuse the bundled dependencies. pip
  # ignores installed packages with --target and resolves/downloads them again.
  echo "uv==${GREEN_UV_VERSION}" >> "$req_file"

  # Platform-specific pins / exclusions (see write_green_overrides in _common.sh).
  local override_file=""
  override_file="$(write_green_overrides "$plat" || true)"
  if [[ -n "$override_file" ]]; then
    echo "[package] ${plat}: using overrides → ${override_file}" >&2
    cat "$override_file" >&2 || true
  fi

  echo "[package] ${plat}: staging → ${staging}"
  # macOS realpath lacks GNU -m. Only resolve an existing, unlinked directory.
  local release_root
  release_root="$(CDPATH= cd -P -- "$GREEN_RELEASE" && pwd -P)"
  if [[ -L "$staging" || -e "$staging" ]]; then
    if [[ -L "$staging" || ! -d "$staging" ]] ||
        [[ "$(CDPATH= cd -P -- "$staging" && pwd -P)" != "${release_root}/KXCZ-${plat}" ]]; then
      echo "[package] staging path escaped the selected release directory" >&2
      exit 1
    fi
    rm -rf "$staging"
  fi
  # A path that appeared after the check must not be reused.
  mkdir "$staging"
  mkdir "${staging}/packages"
  cp -a "$runtime" "${staging}/runtime"

  local common_args=(
    --target "${staging}/packages"
    --python-platform "$pyplat"
    --python-version 3.12
    # Never compile cryptography from sdist: on Intel macOS that links
    # Homebrew OpenSSL and breaks portable zips on machines without brew.
    --only-binary cryptography
  )
  if [[ -n "$override_file" ]]; then
    common_args+=( --overrides "$override_file" )
  fi
  local offline_args=()
  local host
  host="$(host_plat)"
  echo "[package] ${plat}: host=${host} RUNNER_ARCH=${RUNNER_ARCH:-} GREEN_HOST_PLAT=${GREEN_HOST_PLAT:-}" >&2

  # Last-resort correction: packaging windows-arm64 while shell looks amd64, but
  # Actions/toolcache clearly provides ARM64 (matches the failing CI symptom).
  if [[ "$plat" == "windows-arm64" && "$host" == "windows-amd64" ]]; then
    local py_arch=""
    py_arch="$(python_machine_arch 2>/dev/null || true)"
    if [[ "${RUNNER_ARCH:-}" == "ARM64" || "$py_arch" == "arm64" ]]; then
      echo "[package] ${plat}: overriding host windows-amd64 → windows-arm64 (RUNNER_ARCH=${RUNNER_ARCH:-} python=${py_arch:-unknown})" >&2
      host=windows-arm64
    fi
  fi

  # uv pip resolves against the host interpreter. macOS /usr/bin/python3 is
  # often Xcode 3.9, which cannot satisfy octop's requires-python >=3.12.
  if [[ "$plat" == "$host" ]]; then
    local install_python
    install_python="$(runtime_python "${staging}/runtime")"
    if [[ ! -x "$install_python" && ! -f "$install_python" ]]; then
      echo "[package] portable python missing: ${install_python}" >&2
      exit 1
    fi
    echo "[package] ${plat}: resolving with ${install_python}" >&2
    common_args+=( --python "$install_python" )
  else
    uv python install 3.12 >/dev/null
    echo "[package] ${plat}: resolving with uv-managed CPython 3.12" >&2
    common_args+=( --python 3.12 )
  fi

  # Cross-platform: refuse compiling sdists on the host (wrong ABI). Prefer
  # binary wheels only; for Linux use desktop/portable/package-linux-docker.sh.
  if [[ "$plat" != "$host" ]]; then
    common_args+=( --only-binary ":all:" )
    echo "[package] ${plat}: cross-assemble from ${host} (binary wheels only)" >&2
  fi

  if [[ "${OCTOP_GREEN_OFFLINE:-0}" == "1" ]]; then
    if ! wheel_cache_usable "$wheel_dir"; then
      echo "[package] OCTOP_GREEN_OFFLINE=1 but wheels cache incomplete (requires uv==${GREEN_UV_VERSION}): ${wheel_dir}" >&2
      echo "  Run: bash desktop/portable/vendor-wheels.sh ${plat}" >&2
      exit 1
    fi
    echo "[package] ${plat}: offline install from ${wheel_dir}"
    offline_args+=( --no-index --find-links "$wheel_dir" )
  elif wheel_cache_usable "$wheel_dir"; then
    echo "[package] ${plat}: install preferring local wheels (+ PyPI fallback)"
    offline_args+=( --find-links "$wheel_dir" )
  else
    echo "[package] ${plat}: online install from locked requirements"
  fi

  # Install locked deps first, then the local octop wheel without re-resolving deps.
  # bash 3.2 + set -u: empty array expansion is unbound — branch explicitly.
  set +e
  if [[ ${#offline_args[@]} -gt 0 ]]; then
    uv pip install "${common_args[@]}" "${offline_args[@]}" -r "$req_file"
    status=$?
    if [[ $status -eq 0 ]]; then
      uv pip install "${common_args[@]}" "${offline_args[@]}" --no-deps "$octop_whl"
      status=$?
    fi
  else
    uv pip install "${common_args[@]}" -r "$req_file"
    status=$?
    if [[ $status -eq 0 ]]; then
      uv pip install "${common_args[@]}" --no-deps "$octop_whl"
      status=$?
    fi
  fi
  # Windows markers: ensure pywin32 landed (mcp needs pywintypes).
  if [[ $status -eq 0 && "$plat" == windows-* ]]; then
    if [[ ! -d "${staging}/packages/pywin32_system32" ]]; then
      echo "[package] ${plat}: pywin32 missing — installing explicitly" >&2
      if [[ ${#offline_args[@]} -gt 0 ]]; then
        uv pip install "${common_args[@]}" "${offline_args[@]}" pywin32
      else
        uv pip install "${common_args[@]}" pywin32
      fi
      status=$?
    fi
  fi
  set -e
  if [[ $status -ne 0 ]]; then
    echo "[package] install failed for ${plat} (exit ${status})" >&2
    if [[ "$plat" != "$host" && "$plat" == linux-* ]]; then
      echo "  Tip: build Linux zips in Docker:" >&2
      echo "    bash desktop/portable/package-linux-docker.sh ${plat}" >&2
    elif [[ "$plat" != "$host" && "$plat" == windows-* ]]; then
      echo "  Tip: build Windows zips on a Windows host (or CI):" >&2
      echo "    make -f desktop/portable/Makefile green GREEN_PLAT=${plat}" >&2
    fi
    exit "$status"
  fi

  cp "${TEMPLATES}/start.sh" "${staging}/start.sh"
  cp "${TEMPLATES}/start.bat" "${staging}/start.bat"
  cp "${TEMPLATES}/launch.py" "${staging}/launch.py"
  cp "${TEMPLATES}/README.txt" "${staging}/README.txt"
  chmod +x "${staging}/start.sh"

  # Skill scripts start Python independently of launch.py, including with -I.
  # Keep package resolution relative so a relocated installer still works.
  local child_site
  if [[ "$plat" == windows-* ]]; then
    child_site="${staging}/runtime/Lib/site-packages"
  else
    child_site="${staging}/runtime/lib/python3.12/site-packages"
  fi
  mkdir -p "$child_site"
  if [[ -e "${child_site}/sitecustomize.py" ]]; then
    echo "[package] refusing to replace the runtime's existing sitecustomize.py" >&2
    exit 1
  fi
  cp "${TEMPLATES}/sitecustomize.py" "${child_site}/sitecustomize.py"

  # Windows: pywin32 DLLs must be findable next to python.exe (or on PATH).
  # --target installs leave them under packages/pywin32_system32 only.
  if [[ "$plat" == windows-* ]]; then
    fix_windows_pywin32 "$staging" || {
      echo "[package] WARNING: pywin32 DLL fix failed — Windows runtime may miss pywintypes" >&2
    }
  fi

  # macOS: reject Homebrew-linked native extensions before zipping.
  verify_no_homebrew_dylibs "${staging}/packages" "$plat"

  if [[ -n "${KXCZ_CLIENT_BUNDLE:-}" ]]; then
    if [[ "$plat" != "$host" || "$plat" != windows-* ]]; then
      echo "[package] company customer media currently requires a native Windows runner" >&2
      exit 1
    fi
    if [[ ! -f "${KXCZ_NODE_BIN_DIR:-}/node.exe" || ! -f "${KXCZ_NODE_BIN_DIR:-}/LICENSE" ||
          ! -d "${KXCZ_NODE_PACKAGE:-}/node_modules" ]]; then
      echo "[package] set KXCZ_NODE_BIN_DIR (node.exe + LICENSE) and KXCZ_NODE_PACKAGE (locked modules)" >&2
      exit 1
    fi
    mkdir -p "${staging}/company-content" "${staging}/company-node" "${staging}/node"
    if [[ "${KXCZ_COMPANY_PROFILE_GENERATION:-}" == "v2" ]]; then
      if [[ "$plat" != windows-amd64 || -z "${KXCZ_VOICE_BUNDLE:-}" ]]; then
        echo "[package] Windows x64 customer media requires the reviewed KXCZ_VOICE_BUNDLE" >&2
        exit 1
      fi
      "${staging}/runtime/python.exe" -I "${REPO_ROOT}/desktop/portable/voice_bundle.py" --stage "${KXCZ_VOICE_BUNDLE}" "${staging}"
    fi
    if [[ -n "${KXCZ_TAX_ADVISOR_SOURCE:-}${KXCZ_TAX_ADVISOR_CLI:-}${KXCZ_TAX_ANALYSIS_EXE:-}${KXCZ_TAX_EMBEDDED_EXE:-}${KXCZ_TAX_ADVISOR_OVERLAY:-}" ]]; then
      if [[ "$plat" != windows-amd64 ]]; then
        echo "[package] tax advisor requires a Windows x64 customer build" >&2
        exit 1
      fi
      "${staging}/runtime/python.exe" -I "${REPO_ROOT}/scripts/windows/build_tax_advisor.py" \
        --source "${KXCZ_TAX_ADVISOR_SOURCE:?set the official tax advisor installation folder}" \
        --cli "${KXCZ_TAX_ADVISOR_CLI:?set the tax-advisor-cli.exe build}" \
        --analysis "${KXCZ_TAX_ANALYSIS_EXE:?set the tax-analysis.exe build}" \
        --embedded "${KXCZ_TAX_EMBEDDED_EXE:?set the tax-embedded.exe build}" \
        --overlay "${KXCZ_TAX_ADVISOR_OVERLAY:?set the 1219 runtime overlay}" \
        --output "${staging}/tax-advisor"
    fi
    # Explicit allowlists exclude npm credentials, local profiles and signing private keys.
    local public_file
    for public_file in client.json trust.json content.zip release.json; do
      cp "${KXCZ_CLIENT_BUNDLE}/${public_file}" "${staging}/company-content/${public_file}"
    done
    cp "${KXCZ_NODE_BIN_DIR}/node.exe" "${KXCZ_NODE_BIN_DIR}/LICENSE" "${staging}/node/"
    cp "${KXCZ_NODE_PACKAGE}/package.json" "${KXCZ_NODE_PACKAGE}/package-lock.json" "${staging}/company-node/"
    cp -a "${KXCZ_NODE_PACKAGE}/node_modules" "${staging}/company-node/"
    "${staging}/runtime/python.exe" -I -c '
import runpy, sys
from pathlib import Path
root = Path(sys.argv[1]).resolve()
runpy.run_path(str(root / "launch.py"), run_name="_package_probe")["_bootstrap"]()
from octop.infra.content.bundle import inspect_bundle
from octop.infra.content.release import verify_release
from octop.infra.content.runtime import capabilities, trusted_keys
from octop import __version__
bundle = root / "company-content"
profile, _ = inspect_bundle(bundle)
verify_release((bundle / "content.zip").read_bytes(), (bundle / "release.json").read_bytes(),
               trusted_keys(bundle / "trust.json"), app_version=__version__, capabilities=capabilities())
print("Company content and bundled runtime dependencies verified:", profile["content_version"])
' "$staging"
  fi

  {
    echo "platform=${plat}"
    echo "python=${PBS_PY}"
    echo "pbs_tag=${PBS_TAG}"
    sed -n 's/^version[[:space:]]*=[[:space:]]*"\([^"]*\)".*/octop_version=\1/p' \
      "${REPO_ROOT}/pyproject.toml" | head -1
  } > "${staging}/VERSION.txt"

  rm -f "$zip_path"
  echo "[package] ${plat}: zipping → ${zip_path}"
  local zip_name
  zip_name="$(basename "$zip_path")"
  (
    cd "$GREEN_RELEASE"
    if [[ -n "${KXCZ_CLIENT_BUNDLE:-}" && "${KXCZ_COMPANY_PROFILE_GENERATION:-}" == "v2" ]]; then
      customer_flags=(--bundle-feishu --bundle-models)
      if [[ "${KXCZ_BUNDLE_TOOLS:-0}" == "1" ]]; then
        customer_flags+=(--bundle-tools)
      fi
      "$(runtime_python "${staging}/runtime")" -I -B "${REPO_ROOT}/desktop/portable/archive.py" \
        "$zip_name" "KXCZ-${plat}" "${customer_flags[@]}"
    elif command -v zip >/dev/null 2>&1; then
      zip -qry "$zip_name" "KXCZ-${plat}"
    else
      # Windows command discovery can find the Store's nonfunctional python3
      # alias. Use the runtime we just verified instead of that host alias.
      if [[ "$plat" == "$host" ]]; then
        py="$(runtime_python "${staging}/runtime")"
      else
        py="$(uv python find 3.12)"
      fi
      "$py" -I "${REPO_ROOT}/desktop/portable/archive.py" "$zip_name" "KXCZ-${plat}"
    fi
  )
  echo "[package] wrote ${zip_path}"
}

main() {
  local plat="${1:-}"
  if [[ -z "$plat" ]]; then
    plat="$(host_plat)"
  fi
  if ! is_known_plat "$plat"; then
    echo "unknown platform: $plat (known: ${ALL_PLATS[*]})" >&2
    exit 1
  fi
  assemble_one "$plat"
}

main "${1:-}"
