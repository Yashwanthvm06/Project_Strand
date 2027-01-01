"""
🧬 Strand DNA — Git Pre-Commit Hook Enforcement
Turns Strand drift checks from advisory warnings into physical commit gates.

Usage:
    python -m strand.hook install [--root PATH] [--strict] [--force]
    python -m strand.hook uninstall [--root PATH]
    python -m strand.hook run [--root PATH] [--strict]
    python -m strand.hook status [--root PATH]
"""

import argparse
import os
from pathlib import Path
import subprocess
import sys

from .drift import DriftDetector
from .store import StrandStore


HOOK_MARKER = "# strand-dna-hook"


def _resolve_hooks_dir(project_root: Path) -> Path:
    proc = subprocess.run(
        ["git", "rev-parse", "--git-path", "hooks"],
        cwd=str(project_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Not a Git repository: {project_root}")
    raw = proc.stdout.strip()
    p = Path(raw)
    return p if p.is_absolute() else (project_root / p)


def install(
    project_root: str,
    strict: bool = False,
    force: bool = False,
    post_commit: bool = False,
) -> Path:
    """Install Windows/POSIX-safe pre-commit (and optional post-commit auto-capture) hooks."""
    root = Path(project_root).resolve()
    hooks_dir = _resolve_hooks_dir(root)
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path = hooks_dir / "pre-commit"

    if hook_path.exists() and not force:
        existing = hook_path.read_text(encoding="utf-8", errors="replace")
        if HOOK_MARKER not in existing:
            raise FileExistsError(
                f"Existing non-Strand hook at {hook_path}. Pass force=True to overwrite."
            )

    # Preserve virtualenv symlink path rather than dereferencing .venv/bin/python -> /usr/bin/python3.x
    py_exe = Path(os.path.abspath(sys.executable)).as_posix()
    pkg_parent = Path(__file__).resolve().parent.parent.as_posix()
    strict_flag = "True" if strict else "False"

    # Use native Python shebang (avoids MSYS2 sh.exe / env.exe crashes on Windows)
    script = (
        f"#!{py_exe}\n"
        f"{HOOK_MARKER}\n"
        "import sys\n"
        f"pkg_parent = {pkg_parent!r}\n"
        "if pkg_parent not in sys.path:\n"
        "    sys.path.insert(0, pkg_parent)\n"
        "from strand.hook import run\n"
        f"sys.exit(run({root.as_posix()!r}, strict={strict_flag}))\n"
    )
    hook_path.write_text(script, encoding="utf-8", newline="\n")
    if os.name != "nt":
        os.chmod(hook_path, 0o755)

    if post_commit:
        pc_path = hooks_dir / "post-commit"
        if not pc_path.exists() or force or HOOK_MARKER in pc_path.read_text(encoding="utf-8", errors="replace"):
            pc_script = (
                f"#!{py_exe}\n"
                f"{HOOK_MARKER}\n"
                "import sys\n"
                f"pkg_parent = {pkg_parent!r}\n"
                "if pkg_parent not in sys.path:\n"
                "    sys.path.insert(0, pkg_parent)\n"
                "from strand.hook import run_capture\n"
                f"sys.exit(run_capture({root.as_posix()!r}))\n"
            )
            pc_path.write_text(pc_script, encoding="utf-8", newline="\n")
            if os.name != "nt":
                os.chmod(pc_path, 0o755)
    return hook_path


def run_capture(project_root: str) -> int:
    """Zero-token Git post-commit hook: saves ~300 B commit delta to sessions.json."""
    store = StrandStore(project_root)
    if not store.is_initialized():
        return 0
    from .onboarding import OnboardingGate
    OnboardingGate(store).auto_capture_commit()
    return 0


def uninstall_project(project_root: str, purge_strand: bool = False) -> dict:
    """Remove Strand Git hooks, strip <!-- strand-dna --> blocks from rule files, and optionally purge .strand/."""
    import re
    import shutil

    root = Path(project_root).resolve()
    hooks_removed = False
    try:
        hooks_removed = uninstall(str(root))
    except RuntimeError:
        pass

    rules_cleaned = []
    for fname in ("CLAUDE.md", ".cursorrules", "AGENTS.md", "GEMINI.md"):
        fpath = root / fname
        if not fpath.is_file():
            continue
        content = fpath.read_text(encoding="utf-8", errors="replace")
        if "<!-- strand-dna -->" not in content:
            continue
        # Strip bounded <!-- strand-dna --> ... <!-- /strand-dna --> blocks (or legacy 2-line block)
        if "<!-- /strand-dna -->" in content:
            new_text = re.sub(
                r"\s*<!-- strand-dna -->.*?<!-- /strand-dna -->\s*",
                "\n",
                content,
                flags=re.DOTALL,
            ).strip()
        else:
            lines = content.splitlines(keepends=True)
            kept = []
            skip_next = False
            for ln in lines:
                if "<!-- strand-dna -->" in ln:
                    skip_next = True
                    continue
                if skip_next:
                    skip_next = False
                    if "strand_session(" in ln or "strand-dna" in ln:
                        continue
                kept.append(ln)
            new_text = "".join(kept).strip()
        if not new_text:
            fpath.unlink()
        else:
            fpath.write_text(new_text + "\n", encoding="utf-8")
        rules_cleaned.append(fname)

    purged = False
    strand_dir = root / ".strand"
    if purge_strand and strand_dir.exists():
        shutil.rmtree(strand_dir, ignore_errors=True)
        purged = True

    return {
        "hooks_removed": hooks_removed,
        "rules_cleaned": rules_cleaned,
        "strand_purged": purged,
    }


def uninstall(project_root: str) -> bool:
    """Remove Strand-managed pre-commit and post-commit hooks if present."""
    root = Path(project_root).resolve()
    hooks_dir = _resolve_hooks_dir(root)
    removed = False
    for name in ("pre-commit", "post-commit"):
        hook_path = hooks_dir / name
        if not hook_path.exists():
            continue
        content = hook_path.read_text(encoding="utf-8", errors="replace")
        if HOOK_MARKER in content:
            hook_path.unlink()
            removed = True
    return removed


def status(project_root: str) -> dict:
    """Return hook installation status for a project."""
    root = Path(project_root).resolve()
    try:
        hooks_dir = _resolve_hooks_dir(root)
        hook_path = hooks_dir / "pre-commit"
        pc_path = hooks_dir / "post-commit"
    except RuntimeError:
        return {"is_git_repo": False, "installed": False, "post_commit_installed": False}
    installed = hook_path.exists() and HOOK_MARKER in hook_path.read_text(
        encoding="utf-8", errors="replace"
    )
    pc_installed = pc_path.exists() and HOOK_MARKER in pc_path.read_text(
        encoding="utf-8", errors="replace"
    )
    return {
        "is_git_repo": True,
        "installed": installed,
        "post_commit_installed": pc_installed,
        "hook_path": str(hook_path),
    }


def run(project_root: str, strict: bool = False) -> int:
    """Execute staged-only drift audit; return 1 to block commit, 0 to allow."""
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    store = StrandStore(project_root)
    if not store.is_initialized():
        return 0

    detector = DriftDetector(store)
    result = detector.audit_git_changes(staged_only=True)

    for warn in result.get("warnings", []):
        print(f"[strand] WARN: {warn['message']}", file=sys.stderr)
    for block in result.get("blocks", []):
        print(f"[strand] BLOCK: {block['message']}", file=sys.stderr)

    if not result.get("allowed", True):
        print("[strand] Commit blocked by Strand DNA governance.", file=sys.stderr)
        return 1
    if strict and result.get("warnings"):
        print("[strand] Commit blocked by Strand DNA (--strict warnings).", file=sys.stderr)
        return 1
    return 0


def run_ci(
    project_root: str,
    base_ref: str = "",
    head_ref: str = "HEAD",
    strict: bool = False,
    allow_governance_updates: bool = False,
) -> int:
    """Execute CI commit-range governance audit (catches --no-verify local hook bypasses)."""
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    store = StrandStore(project_root)
    if not store.is_initialized():
        return 0

    detector = DriftDetector(store)
    result = detector.audit_git_range(
        base_ref=base_ref,
        head_ref=head_ref,
        allow_governance_updates=allow_governance_updates,
    )
    for warn in result.get("warnings", []):
        print(f"[strand-ci] WARN: {warn['message']}", file=sys.stderr)
    for block in result.get("blocks", []):
        print(f"[strand-ci] BLOCK: {block['message']}", file=sys.stderr)

    if not result.get("allowed", True):
        print("[strand-ci] Push/PR blocked by Strand DNA CI governance.", file=sys.stderr)
        return 1
    if strict and result.get("warnings"):
        print("[strand-ci] Push/PR blocked by Strand DNA (--strict warnings).", file=sys.stderr)
        return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="strand-hook", description="Strand DNA Git Hook & CI Guard")
    parser.add_argument("command", choices=["install", "uninstall", "run", "status", "ci"])
    parser.add_argument("--root", default=os.getcwd(), help="Project root path")
    parser.add_argument("--strict", action="store_true", help="Block on warnings as well")
    parser.add_argument("--force", action="store_true", help="Overwrite existing hook")
    parser.add_argument("--post-commit", action="store_true", help="Also install zero-token post-commit auto-capture")
    parser.add_argument("--base", default="", help="CI base commit/ref for 'ci' range audit")
    parser.add_argument("--head", default="HEAD", help="CI head commit/ref for 'ci' range audit")
    parser.add_argument(
        "--allow-governance-updates",
        action="store_true",
        help="Allow deliberate .strand/ lock/decision changes in CI audit",
    )
    args = parser.parse_args()

    if args.command == "install":
        p = install(args.root, strict=args.strict, force=args.force, post_commit=args.post_commit)
        print(f"Installed Strand pre-commit hook: {p}" + (" (+ post-commit)" if args.post_commit else ""))
    elif args.command == "uninstall":
        ok = uninstall(args.root)
        print("Removed Strand Git hooks (pre-commit / post-commit)." if ok else "No Strand hook to remove.")
    elif args.command == "status":
        print(status(args.root))
    elif args.command == "run":
        sys.exit(run(args.root, strict=args.strict))
    elif args.command == "ci":
        sys.exit(
            run_ci(
                args.root,
                base_ref=args.base,
                head_ref=args.head,
                strict=args.strict,
                allow_governance_updates=args.allow_governance_updates,
            )
        )


if __name__ == "__main__":
    main()
