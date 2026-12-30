#!/usr/bin/env python3
"""Bounded-memory, read-only WAVE triage. Flags are review cues, not listening or repair."""
import argparse
import json
import math
from pathlib import Path
import struct

from revision_guard import inspect_set, stable
from wav_check import header, need

LABELS = {'internal_quiet': '曲中近静音', 'quiet_left': '左声道接近静音', 'quiet_right': '右声道接近静音',
          'mono_loss': '折单声道明显衰减', 'dc_offset': '持续直流偏置线索', 'rail': '连续满幅或超幅',
          'hot_start': '文件起点电平较高', 'hot_end': '文件终点电平较高'}


class Events:
    """Coalesce across read boundaries. Keep a bounded number of examples per kind."""
    def __init__(self, rate, total, limit):
        self.rate, self.total, self.limit = rate, total, limit
        self.count = {}
        self.examples = []
        self.pending = {}

    def record(self, name, start, end, minimum, channel=None):
        if end - start < minimum or (name == 'internal_quiet' and (start == 0 or end == self.total)):
            return
        self.count[name] = self.count.get(name, 0) + 1
        if self.count[name] <= self.limit:
            self.examples.append({'kind': name, 'start_frame': start, 'end_frame': end,
                                  'start_s': round(start / self.rate, 7), 'end_s': round(end / self.rate, 7),
                                  'channel': channel})

    def mark(self, name, start, end, minimum, channel=None):
        key = (name, channel)
        if key in self.pending:
            lo, hi, need_frames = self.pending[key]
            if hi == start:
                start = lo
            else:
                self.record(name, lo, hi, need_frames, channel)
        self.pending[key] = start, end, minimum

    def finish(self):
        for (name, channel), (lo, hi, minimum) in self.pending.items():
            self.record(name, lo, hi, minimum, channel)
        self.examples.sort(key=lambda row: row['start_frame'])


def scan(path, limit):
    import numpy as np
    import soundfile as sf
    before = inspect_set([path])
    with path.open('rb') as f:
        h = header(f, before[path][2])
    total, rate, channels = h['frames'], h['rate'], h['channels']
    need(channels in (1, 2) and 8000 <= rate <= 384000, 'use a dedicated multichannel or alternate-rate checker')
    window = round(rate * .05)
    high = 1 if h['encoding'] == 'float' else 1 - 2.0 ** (1 - h['bits'])
    events = Events(rate, total, limit)
    pos = 0
    peaks, sums = np.zeros(channels), np.zeros(channels)
    rails = np.zeros(channels, dtype=np.int64)
    with sf.SoundFile(path) as f:
        need((f.frames, f.samplerate, f.channels) == (total, rate, channels), 'decoder/header mismatch')
        while pos < total:
            length = min(20 * window, total - pos)
            block = f.read(length, dtype='float64', always_2d=True)
            need(len(block) == length and np.isfinite(block).all(), 'short read or NaN/Inf')
            peaks = np.maximum(peaks, np.abs(block).max(axis=0))
            need(peaks.max() < 1e100, 'unsafe floating point magnitude')
            sums += block.sum(axis=0)
            if pos == 0 and np.abs(block[0]).max() > .03:
                events.record('hot_start', 0, 1, 1)
            if pos + length == total and np.abs(block[-1]).max() > .03:
                events.record('hot_end', total-1, total, 1)
            for j, samples in enumerate(block.T):
                if length == 20 * window and abs(samples.mean()) >= .01:
                    events.mark('dc_offset', pos, pos + length, 20 * window, j + 1)
                full = (samples <= -1) | (samples >= high)
                rails[j] += full.sum()
                if full.any():
                    edges = np.flatnonzero(np.diff(full, prepend=False, append=False))
                    for lo, hi in edges.reshape(-1, 2):
                        events.mark('rail', pos + int(lo), pos + int(hi), 3, j + 1)
            for offset in range(0, length, window):
                x = block[offset:offset+window]
                start, end = pos + offset, pos + offset + len(x)
                power = (x * x).mean(axis=0)
                if power.max() <= 1e-8:
                    events.mark('internal_quiet', start, end, window * 2)
                if channels == 2 and power.max() >= 1e-5:
                    if power.min() <= 1e-8:
                        events.mark('quiet_left' if power[0] < power[1] else 'quiet_right', start, end, window * 2)
                    mono = (x[:, 0] + x[:, 1]) * .5
                    if (mono * mono).mean() <= power.mean() * 10**(-12/10):
                        events.mark('mono_loss', start, end, window * 2)
            pos += length
    stable(before)
    events.finish()
    silent = not peaks.any()
    return {'rate': rate, 'frames_checked': pos, 'duration_s': round(total / rate, 7),
            'window_frames': window, 'sample_peak_dbfs': [round(20*math.log10(v), 5) if v else None for v in peaks],
            'mean_by_channel': (sums / total).tolist(), 'rail_samples': rails.tolist(),
            'silent_channels': [i+1 for i, v in enumerate(peaks) if not v],
            'counts': events.count, 'examples': events.examples,
            'omitted': sum(events.count.values()) - len(events.examples), 'limit_per_kind': limit,
            'status': 'silent' if silent else 'review' if events.count or rails.any() or not peaks.all() else 'no_flags',
            'audio_reviewed': False, 'audio_modified': False}


def text(report):
    print(f"全文件 {report['duration_s']:.3f} 秒，已测 {report['frames_checked']} 帧。未听音、未修改。")
    print('各声道满幅或超幅采样数：' + '、'.join(map(str, report['rail_samples'])))
    if report['silent_channels']:
        print('全程数字静音声道：' + '、'.join(map(str, report['silent_channels'])))
    for key, count in report['counts'].items():
        print(f'{LABELS[key]}：{count} 处。')
    for row in report['examples']:
        suffix = f"，声道 {row['channel']}" if row['channel'] else ''
        print(f"{row['start_s']:.5f} 到 {row['end_s']:.5f} 文件秒：{LABELS[row['kind']]}{suffix}。")
    if report['omitted']:
        print(f"另有 {report['omitted']} 处未列出，提高 --limit 可显示更多。")
    print('技术线索不是听感结论。' if report['status'] != 'no_flags' else '未触发所选阈值，不代表通过听审。')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('file', type=Path)
    p.add_argument('--limit', type=int, default=8, help='example cap per event class (1..1000)')
    p.add_argument('--text', action='store_true', help='plain Chinese time list instead of JSON')
    a = p.parse_args()
    try:
        need(1 <= a.limit <= 1000, 'expected 1..1000 examples per kind')
        report = scan(a.file, a.limit)
        if a.text:
            text(report)
        else:
            print(json.dumps(report, indent=2, allow_nan=False))
        return {'no_flags': 0, 'review': 1, 'silent': 2}[report['status']]
    except (OSError, ImportError, RuntimeError, ValueError, struct.error, OverflowError) as exc:
        p.error(str(exc))


if __name__ == '__main__':
    raise SystemExit(main())
