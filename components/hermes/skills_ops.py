"""Container-side bundled skill diff and reset helper for Private Hermes.

Runs inside the networkless ``hermes-config`` service (UID/GID 10000) and
delegates manifest inspection, diffing, ownership checks, and atomic directory
replacement directly to Hermes's own ``tools.skills_sync`` modules.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import sys


def _format_make_cmd(target: str, *, skill: str = '', profile: str = '') -> str:
    parts = ['make', target]
    if skill:
        rendered = skill if skill == '<name>' else shlex.quote(skill)
        parts.append(f'SKILL={rendered}')
    if profile:
        parts.append(f'PROFILE={shlex.quote(profile)}')
    return ' '.join(parts)


def _resolve_profile(profile: str) -> str:
    """Validate and activate a profile's HERMES_HOME before importing skills modules."""
    raw = (profile or '').strip()
    if not raw:
        return ''
    from hermes_cli.profiles import normalize_profile_name, resolve_profile_env
    try:
        resolved = resolve_profile_env(raw)
    except (ValueError, FileNotFoundError) as error:
        raise SystemExit(str(error)) from None
    canon = normalize_profile_name(raw)
    if canon == 'default':
        return ''
    os.environ['HERMES_HOME'] = resolved
    return canon


def _load_hermes_modules():
    from tools import skill_usage, skills_sync, skills_sync_bundled_ops, skills_sync_optional
    return skills_sync, skills_sync_bundled_ops, skill_usage, skills_sync_optional


def _has_symlink_ancestor(skills_dir: Path, dest: Path) -> bool:
    current = dest
    while current != skills_dir and current != current.parent:
        if current.is_symlink():
            return True
        current = current.parent
    return False


def _has_unsafe_symlink(skills_dir: Path, dest: Path) -> bool:
    if _has_symlink_ancestor(skills_dir, dest):
        return True
    if not dest.is_dir():
        return False
    for root, dirs, files in os.walk(dest, followlinks=False):
        root_path = Path(root)
        for entry in (*dirs, *files):
            if (root_path / entry).is_symlink():
                return True
    return False


def _is_hub_owned(name: str, rel_dest: str, skill_usage, hub_paths: set[str]) -> bool:
    if skill_usage.is_hub_installed(name):
        return True
    return any(
        path == rel_dest or path.startswith(rel_dest + '/') or rel_dest.startswith(path + '/')
        for path in hub_paths
    )


def _print_skill_diff(name: str, result: dict) -> None:
    print(f'=== {name} ===')
    if not result.get('modified'):
        print('Matches current packaged version (manifest tracks an older origin hash; reset to re-baseline).')
        return
    for entry in result.get('diffs') or []:
        status = entry.get('status')
        if status == 'modified':
            print(entry.get('diff', '').rstrip('\n'))
        elif status == 'added':
            print(f"+ only in your copy: {entry.get('path')}")
        elif status == 'removed':
            print(f"- only in packaged default: {entry.get('path')}")
        else:
            print(f"~ {entry.get('path')}: binary file differs")


def _cmd_list(profile: str) -> int:
    skills_sync, bundled_ops, _, _ = _load_hermes_modules()
    manifest_file = skills_sync._manifest_file()
    initialized = manifest_file.is_file()
    modified = [entry['name'] for entry in bundled_ops.list_user_modified_bundled_skills()] if initialized else []
    print(json.dumps({
        'profile': profile or 'default',
        'initialized': initialized,
        'modified': modified,
    }))
    return 0


def _cmd_diff(profile: str, skill: str) -> int:
    skills_sync, bundled_ops, _, _ = _load_hermes_modules()
    ss, manifest, bundled_dir, bundled_by_name = bundled_ops._bundled_state()
    skills_dir = ss._skills_dir()
    if skill:
        src = bundled_by_name.get(skill)
        if src is not None:
            dest = ss._compute_relative_dest(src, bundled_dir)
            if _has_unsafe_symlink(skills_dir, dest):
                print(f"Refusing to diff '{skill}': {dest} contains a symlink.", file=sys.stderr)
                return 1
        result = bundled_ops.diff_bundled_skill(skill)
        if not result.get('ok'):
            print(result.get('message', f'Could not diff skill {skill!r}.'), file=sys.stderr)
            return 1
        if not result.get('modified'):
            origin = manifest.get(skill, '')
            if src is not None and origin and origin != ss.dir_hash(src):
                _print_skill_diff(skill, result)
                print()
                print(f"Reset this skill: {_format_make_cmd('skills-reset', skill=skill, profile=profile)}")
                return 0
            print(f"Bundled skill '{skill}' matches packaged defaults.")
            return 0
        _print_skill_diff(skill, result)
        print()
        print(f"Reset this skill: {_format_make_cmd('skills-reset', skill=skill, profile=profile)}")
        return 0

    if not skills_sync._manifest_file().is_file():
        print('No synced bundled skills found yet (run make up first).')
        return 0

    modified = [entry['name'] for entry in bundled_ops.list_user_modified_bundled_skills()]
    if not modified:
        print('All bundled skills match packaged defaults.')
        return 0

    print(f"Modified bundled skills ({len(modified)}): {', '.join(modified)}")
    print()
    had_error = False
    for index, name in enumerate(modified):
        if index:
            print()
        src = bundled_by_name.get(name)
        if src is not None:
            dest = ss._compute_relative_dest(src, bundled_dir)
            if _has_unsafe_symlink(skills_dir, dest):
                print(f"Refusing to diff '{name}': {dest} contains a symlink.", file=sys.stderr)
                had_error = True
                continue
        result = bundled_ops.diff_bundled_skill(name)
        if not result.get('ok'):
            print(result.get('message', f'Could not diff skill {name!r}.'), file=sys.stderr)
            had_error = True
        else:
            _print_skill_diff(name, result)
    if had_error:
        return 1
    print()
    print(f"Reset all modified bundled skills: {_format_make_cmd('skills-reset', profile=profile)}")
    print(f"Reset a single skill: {_format_make_cmd('skills-reset', skill='<name>', profile=profile)}")
    return 0


def _validate_targets(targets: list[str], bundled_ops, skill_usage, skills_sync_optional) -> tuple[list[str], str]:
    """Validate ownership and eligibility of requested skill names before mutating files."""
    ss, manifest, bundled_dir, bundled_by_name = bundled_ops._bundled_state()
    skills_dir = ss._skills_dir()
    suppressed = ss._read_suppressed_names()
    external = ss._build_external_skill_index()
    hub_paths = skills_sync_optional._read_hub_install_paths()
    opted_out = (ss._hermes_home() / ss.NO_BUNDLED_SKILLS_MARKER).exists()
    essential = getattr(ss, 'ESSENTIAL_SKILLS', set())
    validated: list[str] = []
    seen: set[str] = set()
    for name in targets:
        if name in seen:
            continue
        seen.add(name)
        if name not in bundled_by_name:
            return [], (f"'{name}' is not a bundled skill. Non-bundled local and hub-installed "
                        f"skills are not modified by skills-reset.")
        if name in external:
            return [], (f"'{name}' is provided by skills.external_dirs and is not managed in the "
                        f"local bundled skills tree.")
        if name in suppressed and name not in essential:
            return [], (f"'{name}' was pruned by the curator (.curator_suppressed). "
                        f"To restore a pruned built-in skill, run `hermes skills install {name}`.")
        if opted_out and name not in essential:
            return [], (f"This profile opted out of bundled skills (.no-bundled-skills); "
                        f"'{name}' cannot be re-seeded until you run `hermes skills opt-in`.")
        dest = ss._compute_relative_dest(bundled_by_name[name], bundled_dir)
        rel_dest = ss._rel_skills_posix(dest)
        if _is_hub_owned(name, rel_dest, skill_usage, hub_paths):
            return [], (f"'{name}' is installed from the skills hub and is not modified by "
                        f"skills-reset. Use `hermes skills uninstall {name}` first to switch "
                        f"back to the bundled skill.")
        if name not in manifest:
            if dest.exists() or dest.is_symlink():
                return [], (f"'{name}' is not tracked in .bundled_manifest; refusing to overwrite "
                            f"a local skill at {dest}.")
            return [], (f"'{name}' is not tracked in .bundled_manifest (run make up to sync "
                        f"new bundled skills).")
        if _has_symlink_ancestor(skills_dir, dest):
            return [], f"Refusing to replace symlinked skill path {dest}."
        if not dest.exists():
            return [], (f"'{name}' has no local copy at {dest} (deleted locally). "
                        f"To restore a deleted built-in skill, run `hermes skills install {name}`.")
        validated.append(name)
    return validated, ''


def _report_reset_failure(restored: list[str], message: str) -> int:
    if restored:
        print(f"Restored before error ({len(restored)}): {', '.join(restored)}", file=sys.stderr)
    print(message, file=sys.stderr)
    return 1


def _restore_single_skill(name: str, ss, bundled_dir: Path, bundled_by_name: dict[str, Path],
                          manifest: dict[str, str], inventory: dict) -> None:
    """Atomically replace one bundled skill via Hermes's _replace_skill_dir and verify state."""
    src = bundled_by_name[name]
    dest = ss._compute_relative_dest(src, bundled_dir)
    bundled_hash = ss.dir_hash(src)
    ss._replace_skill_dir(src, dest)
    if not dest.exists() or ss.dir_hash(dest) != bundled_hash:
        raise RuntimeError(f"Restored copy of '{name}' at {dest} does not match packaged defaults.")
    manifest[name] = bundled_hash
    inventory[name] = {
        'hash': bundled_hash,
        'paths': sorted(p.as_posix() for p in ss.reference_paths(src)),
    }
    ss._write_manifest(manifest)
    ss.write_reference_inventory(ss._manifest_file(), inventory)
    if ss._read_manifest().get(name) != bundled_hash:
        raise RuntimeError(f"Could not persist updated manifest entry for '{name}'.")


def _cmd_reset(profile: str, skill: str, skills: list[str]) -> int:
    skills_sync, bundled_ops, skill_usage, skills_sync_optional = _load_hermes_modules()
    if not skills_sync._manifest_file().is_file():
        print('No synced bundled skills found yet (run make up first).')
        return 0

    explicit = [skill] if skill else list(skills)
    if explicit:
        targets, error = _validate_targets(explicit, bundled_ops, skill_usage, skills_sync_optional)
        if error:
            print(error, file=sys.stderr)
            return 1
        # Avoid unnecessary rewrite when a single targeted skill is already pristine.
        if len(targets) == 1 and skill:
            ss, manifest, bundled_dir, bundled_by_name = bundled_ops._bundled_state()
            name = targets[0]
            src = bundled_by_name[name]
            dest = ss._compute_relative_dest(src, bundled_dir)
            bundled_hash = ss.dir_hash(src)
            if (
                not _has_unsafe_symlink(ss._skills_dir(), dest)
                and manifest.get(name) == bundled_hash
                and ss.dir_hash(dest) == bundled_hash
            ):
                print(f"Bundled skill '{name}' already matches packaged defaults; nothing to reset.")
                return 0
    else:
        modified = [entry['name'] for entry in bundled_ops.list_user_modified_bundled_skills()]
        if not modified:
            print('All bundled skills match packaged defaults; nothing to reset.')
            return 0
        targets, error = _validate_targets(modified, bundled_ops, skill_usage, skills_sync_optional)
        if error:
            print(error, file=sys.stderr)
            return 1

    ss, manifest, bundled_dir, bundled_by_name = bundled_ops._bundled_state()
    inventory = ss.read_reference_inventory(ss._manifest_file())
    restored: list[str] = []
    for name in targets:
        try:
            _restore_single_skill(name, ss, bundled_dir, bundled_by_name, manifest, inventory)
        except Exception as error:
            return _report_reset_failure(restored, f"Failed to restore skill '{name}': {error}")
        restored.append(name)

    print(f"Restored {len(restored)} bundled skill(s) to packaged defaults: {', '.join(restored)}")
    print('Non-bundled local skills, hub-installed skills, and curator-pruned skills were left untouched.')
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='skills_ops')
    sub = parser.add_subparsers(dest='action', required=True)

    p_list = sub.add_parser('list')
    p_list.add_argument('--profile', default='')

    p_diff = sub.add_parser('diff')
    p_diff.add_argument('--profile', default='')
    p_diff.add_argument('--skill', default='')

    p_reset = sub.add_parser('reset')
    p_reset.add_argument('--profile', default='')
    p_reset.add_argument('--skill', default='')
    p_reset.add_argument('skills', nargs='*', default=[])

    args = parser.parse_args(argv)
    profile = _resolve_profile(args.profile)
    if args.action == 'list':
        return _cmd_list(profile)
    if args.action == 'diff':
        return _cmd_diff(profile, args.skill.strip())
    return _cmd_reset(profile, args.skill.strip(), [s.strip() for s in args.skills if s.strip()])


if __name__ == '__main__':
    raise SystemExit(main())
