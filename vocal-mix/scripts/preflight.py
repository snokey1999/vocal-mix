#!/usr/bin/env python3
"""Offline policy helper. It cannot discover the active model or grant user consent."""
import argparse
import importlib.util
import json
import re
import shutil
import sys


# Accept only explicit, unambiguous family and numeric version labels. The caller
# must have a trusted active-session source; never infer from a config or filename.
VERSION = r'(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})(?:\.(?:0|[1-9][0-9]{0,3}))?'


def model_check(label, codex_session=False):
    label = label.strip().lower()
    found = None
    patterns = [r'codex[ -]?' + VERSION, r'(?:gpt[ -]?)?' + VERSION + r'[ -]codex']
    if codex_session:
        # Only for a trusted Codex runtime reporting its actual OpenAI model, not an alias.
        patterns.append(r'gpt[ -]?' + VERSION + r'(?:[ -]astra)?')
    for pattern in patterns:
        found = re.fullmatch(pattern, label, re.ASCII)
        if found:
            break
    version = tuple(map(int, found.groups())) if found else None
    ok = version is not None and version >= (6, 3)
    return {'status': 'version_ok' if ok else 'ask_and_wait',
            'reason': 'threshold_met' if ok else 'below_threshold' if version else 'unverified',
            'codex_major_minor': version, 'needs_confirmation': not ok,
            'active_model_detected_by_script': False, 'user_consent_granted_by_script': False}


def tools():
    modules = {'numpy': 'numpy', 'soundfile': 'soundfile', 'praat-parselmouth': 'parselmouth',
               'pyloudnorm': 'pyloudnorm', 'Pillow': 'PIL'}
    present = {package: importlib.util.find_spec(module) is not None for package, module in modules.items()}
    present['ffmpeg'] = shutil.which('ffmpeg') is not None
    pairs = ['numpy', 'soundfile']
    recipes = {'file_checks': [], 'scan_sum_rms': pairs, 'pitch': pairs + ['praat-parselmouth'],
               'matched_graph': pairs + ['pyloudnorm', 'Pillow'], 'meter': ['ffmpeg'],
               'gain_print': pairs + ['ffmpeg']}
    return {'python': list(sys.version_info[:3]), 'python_3_10_or_newer': sys.version_info >= (3, 10),
            'discovered_only': present,
            'missing_by_task': {k: [lib for lib in libs if not present[lib]] for k, libs in recipes.items()},
            'tested': False, 'devices_opened': False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    model = sub.add_parser('model', help='classify a trusted active-session ID only; omit if not verified')
    model.add_argument('--active-model', default='')
    model.add_argument('--codex-session', action='store_true', help='verified native Codex session reporting its active OpenAI model')
    sub.add_parser('tools', help='optional dependency discovery only, no installs or plugin loading')
    a = p.parse_args()
    result = model_check(a.active_model, a.codex_session) if a.action == 'model' else tools()
    print(json.dumps(result, indent=2))
    return 3 if result.get('needs_confirmation') else 0


if __name__ == '__main__':
    raise SystemExit(main())
