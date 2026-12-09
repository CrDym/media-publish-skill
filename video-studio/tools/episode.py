"""Build a terminal replay and MP4 from one episode JSON file."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
FPS = 30
DEFAULT_MODEL = {
    'label': 'Claude Opus 4.6', 'assistant': 'Claude',
    'version': 'Opus 4.6', 'provider': 'Anthropic',
}


def text(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{key} 必须是非空字符串')
    return value


def prefixes(message):
    chunks = re.findall(r'[^，。！？；、：]+[，。！？；、：]*|[，。！？；、：]+', message)
    end = 0
    for chunk in chunks:
        for start in range(0, len(chunk), 6):
            end += min(6, len(chunk) - start)
            yield message[:end]


def second_sentence(message):
    for match in re.finditer(r'[。！？]', message):
        if message[match.end():].strip():
            return match.end()
    return 0


def auto_timeline(messages):
    timeline = []
    next_start = 0.12
    for index, message in enumerate(messages):
        content = message['text']
        is_user = message['role'] == 'user'
        final = index == len(messages) - 1
        cues = []
        reveals = list(prefixes(content))
        split = second_sentence(content) if final else 0
        for reveal in reveals:
            if split and cues and len(cues[-1][1]) == split:
                next_start += 1.05
            cues.append([round(next_start, 3), reveal])
            new_count = len(reveal) - (len(cues[-2][1]) if len(cues) > 1 else 0)
            next_start += 0.25 + new_count * (0.085 if is_user else 0.115)
        if is_user:
            at = round(next_start + 0.4, 3)
            timeline.append({**message, 'at': at, 'compose': cues})
            next_start = at + 1.2
        else:
            at = timeline[-1]['at'] + 0.24
            ends = round(next_start + 0.35, 3)
            timeline.append({**message, 'at': round(at, 3), 'starts': cues[0][0],
                             'ends': ends, 'chunks': cues})
            next_start = ends + max(0.8, min(2.3, len(content) * 0.065))
    last = timeline[-1]
    offset = second_sentence(last['text'])
    emphasis_at = next((at for at, value in last['chunks'] if len(value) > offset),
                       last['chunks'][-1][0]) if offset else last['chunks'][-1][0]
    return timeline, math.ceil(last['ends'] + 4.5), {
        'at': emphasis_at,
        'offset': len(last['text'][:offset].encode('utf-16-le')) // 2,
        'focusAt': min(last['starts'] + 0.8, emphasis_at),
    }


def _key_events(script, hook_until, typing_keys):
    """Match the JS key-event schedule in chatgpt-portrait.html:198-225.

    Walks user messages in script order, derives per-letter pinyin events with
    the same begins/duration/floating boundaries and pressUntil semantics, and
    returns a list of {letter,pinyin,character,from,until,pressUntil}.
    Returns an empty list when typing_keys is falsy.
    """
    if not typing_keys:
        return []
    events = []
    for index in range(0, len(script), 2):
        message = script[index]
        previous_reply_end = script[index - 1]['ends'] if index else hook_until
        start = max(hook_until, previous_reply_end, message['compose'][0][0] - 1.5)
        previous = ''
        previous_at = start
        for at, nxt in message['compose']:
            added = nxt[len(previous):]
            syllables = []
            for character in added:
                mapped = typing_keys.get(character)
                syllable = (mapped.lower()
                            if isinstance(mapped, str)
                            else (character.lower()
                                  if isinstance(character, str) and len(character) == 1
                                  and re.fullmatch(r'[a-z]', character, re.I) else ''))
                if syllable and re.fullmatch(r'[a-z]+', syllable):
                    syllables.append((syllable, character))
            letters = []
            for syllable, character in syllables:
                for letter_index, letter in enumerate(syllable):
                    letters.append((letter, syllable[:letter_index + 1], character))
            begins = max(start, previous_at + 0.035, at - 1.5)
            step = (at - begins) / len(letters) if letters else 0
            if step > 0:
                for letter_index, (letter, pinyin, character) in enumerate(letters):
                    events.append({
                        'letter': letter,
                        'pinyin': pinyin,
                        'character': character,
                        'from': begins + letter_index * step,
                        'until': begins + (letter_index + 1) * step,
                        'pressUntil': begins + (letter_index + 0.72) * step,
                    })
            previous = nxt
            previous_at = at
    return events


def _key_clicks(key_events, hook_until, fps=FPS):
    """Audio onsets derived from visible key events at an exact fps sample.

    For each event we sample its visible begin onto the discrete fps grid via
    ceil(from*fps)/fps, which is the first frame that lies inside [from, until)
    and also inside the pressed interval [from, pressUntil). Events that are
    fully before the hook (no visible typing) are skipped.
    """
    clicks = []
    for event in key_events:
        if event['from'] < hook_until and event['until'] <= hook_until:
            continue
        frame = math.ceil(event['from'] * fps)
        sample_time = frame / fps
        if event['from'] <= sample_time < event['until'] \
                and sample_time < event['pressUntil']:
            clicks.append(float(sample_time))
    return clicks


def _score_cues(cues, duration):
    if not isinstance(cues, list) or not cues:
        raise ValueError('scoreCues 需要提供至少一个音符')
    previous = 0
    for cue in cues:
        if not isinstance(cue, list) or len(cue) != 4:
            raise ValueError('配乐音符格式为 [开始秒数, 音名, 时长, 音量]')
        start, note, length, gain = cue
        if not all(type(value) in (int, float) and math.isfinite(value)
                   for value in (start, length, gain)) or not (
                       previous <= start < duration and 0 < length <= duration
                       and 0 < gain <= 1):
            raise ValueError('配乐音符需要按时间排列，时长与音量须为正数')
        if not isinstance(note, str) or not re.fullmatch(
            r'(?:[A-G]|[ACDFG]#|[ABDEG]b)[0-8]', note
        ):
            raise ValueError('配乐音名需使用 D4、F#4 或 Bb3 等格式')
        previous = start
    return cues


def make_plan(data):
    episode_id = text(data, 'id')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,47}', episode_id):
        raise ValueError('id 可用小写英文字母、数字和连字符')
    raw = data.get('messages')
    if not isinstance(raw, list) or len(raw) < 2:
        raise ValueError('messages 需要至少一轮完整对话')
    if len(raw) % 2 and not (
        data.get('format') == 'portrait' and data.get('appearance') == 'replay' and 'timing' in data
    ):
        raise ValueError('以用户消息结束时需要竖屏聊天回放和自定义 timing')
    messages = []
    for index, item in enumerate(raw):
        role = 'assistant' if index % 2 else 'user'
        if not isinstance(item, dict) or item.get('role') != role:
            raise ValueError(f'第 {index + 1} 条消息的 role 应为 {role}')
        messages.append({'role': role, 'text': text(item, 'text')})
    if 'timing' in data:
        timing = data['timing']
        if not isinstance(timing, list) or len(timing) != len(messages):
            raise ValueError('自定义 timing 需要为每条消息提供时间')
        timeline = [{**cue, **message} for cue, message in zip(timing, messages)]
        duration = data['duration']
        emphasis = data['emphasis']
    else:
        timeline, duration, emphasis = auto_timeline(messages)
    duration = round(duration * FPS) / FPS
    prior = 0
    for message in timeline:
        user = message['role'] == 'user'
        cues = message['compose' if user else 'chunks']
        times = [at for at, _ in cues]
        if not times or sorted(set(times)) != times or prior > times[0]:
            raise ValueError('出字时间需要依序递增，并位于前一句结束之后')
        if cues[-1][1] != message['text'] or any(
            not message['text'].startswith(prefix) for _, prefix in cues
        ):
            raise ValueError('出字内容需要按原文逐步补全')
        if user and times[-1] < message['at'] <= duration:
            prior = message['at']
        elif not user and prior <= message['at'] <= message['starts'] == times[0] \
                and times[-1] < message['ends'] < duration:
            prior = message['ends']
        else:
            raise ValueError('发送、回复或片尾时间不在对应范围内')
    model = {**DEFAULT_MODEL, **data.get('model', {})}
    for key in DEFAULT_MODEL:
        text(model, key)
    episode_format = data.get('format', 'landscape')
    if episode_format not in ('landscape', 'portrait'):
        raise ValueError('format 只能为 landscape 或 portrait')
    plan = {
        'id': episode_id, 'title': text(data, 'title'),
        'series': '再问一句', 'model': model, 'duration': duration, 'fps': FPS,
        'format': episode_format,
        'script': timeline, 'emphasis': {'index': len(timeline) - 1, **emphasis},
        'typing': [[at for at, _ in item['compose']] for item in timeline[::2]],
        'send': [item['at'] for item in timeline[::2]],
        'replies': [item['starts'] for item in timeline[1::2]],
        'lastSentence': emphasis['at'],
    }
    if 'scoreCues' in data:
        plan['scoreCues'] = _score_cues(data['scoreCues'], duration)
    if 'scoreVoice' in data:
        if data['scoreVoice'] != 'bass-clarinet' or 'scoreCues' not in plan:
            raise ValueError('scoreVoice 仅支持 bass-clarinet，且需要提供 scoreCues')
        plan['scoreVoice'] = data['scoreVoice']
    if episode_format == 'portrait':
        appearance = data.get('appearance', 'terminal')
        if appearance not in ('terminal', 'chat', 'replay'):
            raise ValueError('竖屏 appearance 只能为 terminal、chat 或 replay')
        plan['appearance'] = appearance
        if data.get('appSafeArea') is True and appearance == 'replay':
            plan['appSafeArea'] = True
        if data.get('hookAlreadySent') is True and appearance == 'replay':
            plan['hookAlreadySent'] = True
        raw_hook = data.get('hook')
        if (not isinstance(raw_hook, list) or len(raw_hook) != 2
                or not all(isinstance(item, str) and item.strip() for item in raw_hook)):
            raise ValueError('竖屏 hook 需要两个非空字符串')
        raw_hook_until = data.get('hookUntil')
        if (not isinstance(raw_hook_until, (int, float)) or isinstance(raw_hook_until, bool)
                or not (0 < raw_hook_until < duration)):
            raise ValueError('竖屏 hookUntil 需为大于 0 且小于时长的数值')
        plan['hook'] = [str(raw_hook[0]), str(raw_hook[1])]
        plan['hookUntil'] = float(raw_hook_until)
        opening_reply = data.get('openingReply')
        if opening_reply is not None:
            if appearance != 'replay' or not isinstance(opening_reply, dict):
                raise ValueError('openingReply 仅用于聊天回放')
            starts, ends = opening_reply['starts'], opening_reply['ends']
            if not (raw_hook_until <= starts < ends <= timeline[0]['compose'][0][0]):
                raise ValueError('开场回复需要在开场气泡和首段输入之间')
            plan['openingReply'] = {
                'role': 'assistant', 'ends': ends, 'chunks': [[starts, text(opening_reply, 'text')]],
            }
        if 'typingKeys' in data:
            typing_keys = data['typingKeys']
            if not isinstance(typing_keys, dict) or not all(
                len(char) == 1 and isinstance(syllable, str) and re.fullmatch(r'[a-z]+', syllable)
                for char, syllable in typing_keys.items()
            ):
                raise ValueError('typingKeys 需要将单个字符对应到不带声调的小写拼音')
            plan['typingKeys'] = typing_keys
        if data.get('syncKeyAudio') is True \
                and appearance == 'replay' and plan.get('typingKeys'):
            typing_start = plan.get('openingReply', {}).get('ends', plan['hookUntil'])
            key_events = _key_events(timeline, typing_start, plan['typingKeys'])
            plan['keyEvents'] = key_events
            plan['keyClicks'] = _key_clicks(key_events, plan['hookUntil'])
            # Blue-dot intervals: assistant "thinking" spans between each user
            # send and the matching reply's first chunk. The new soundtrack keeps
            # these free of typing clicks and whoosh anticipation.
            user_msgs = timeline[::2]
            reply_msgs = timeline[1::2]
            plan['blueDotIntervals'] = [
                [round(user['at'], 6), round(reply['starts'], 6)]
                for user, reply in zip(user_msgs, reply_msgs)
            ]
            if opening_reply is not None:
                plan['blueDotIntervals'].insert(0, [plan['hookUntil'], opening_reply['starts']])
    return plan


def write_html(plan, output):
    if plan.get('appearance') == 'replay':
        template = (ROOT / 'series/chatgpt-portrait.html').read_text(encoding='utf-8')
    elif plan.get('format') == 'portrait':
        template = (ROOT / 'series/terminal-portrait.html').read_text(encoding='utf-8')
    else:
        template = (ROOT / 'series/terminal.html').read_text(encoding='utf-8')
    marker = '<!-- EPISODE_DATA -->'
    if template.count(marker) != 1:
        raise ValueError('终端模板缺少唯一的单集数据入口')
    payload = json.dumps(plan, ensure_ascii=False, allow_nan=False).replace('<', r'\u003c')
    output.write_text(template.replace(marker, f'<script type="application/json" id="episode-data">{payload}</script>'),
                      encoding='utf-8')


def render(plan, output):
    env = {**os.environ, 'PYTHON': sys.executable}
    browser = (Path.home() / 'Library/Caches/ms-playwright/chromium_headless_shell-1208'
               / 'chrome-headless-shell-mac-x64/chrome-headless-shell')
    if browser.is_file():
        env.setdefault('CHROME_EXE', str(browser))
    with tempfile.TemporaryDirectory(prefix='render-', dir=output) as scratch:
        temp = Path(scratch)
        plan_file = temp / 'plan.json'
        plan_file.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
        audio = temp / 'score.wav'
        subprocess.run([sys.executable, str(TOOLS / 'score.py'), '--plan', plan_file,
                        '--out', audio], check=True, env=env)
        frames = round(plan['duration'] * FPS)
        boundaries = [round(frames * i / 3) for i in range(4)]

        def render_part(interval):
            start, end = interval
            movie = temp / f'part-{start}.mp4'
            command = ['node', TOOLS / 'render-segment.mjs', '--root', output,
                       '--page', 'index.html', '--duration', f'{(end - start) / FPS:.9f}',
                       '--frame-offset', f'{start / FPS:.9f}', '--preset', 'veryfast', '--out', movie]
            if plan.get('format') == 'portrait':
                command += ['--width', '1080', '--height', '1920']
            result = subprocess.run(command, env=env, capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(f'第 {start} 帧起的渲染失败\n{result.stdout[-2400:]}\n{result.stderr}')
            return movie

        with ThreadPoolExecutor(max_workers=3) as pool:
            parts = list(pool.map(render_part, zip(boundaries, boundaries[1:])))
        segments = temp / 'segments.txt'
        segments.write_text(''.join(f"file '{part.name}'\n" for part in parts), encoding='utf-8')
        combined = temp / 'combined.mp4'
        subprocess.run(['bash', TOOLS / 'concat-and-encode.sh', segments, audio, combined,
                        f'{frames / FPS:.9f}', str(FPS)], check=True, env=env)
        subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-i', combined, '-map', '0:v:0',
                        '-map', '0:a:0', '-f', 'null', '-'], check=True)
        final = output / f"{plan['id']}.mp4"
        combined.replace(final)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('episode', type=Path)
    parser.add_argument('--preview', action='store_true', help='只生成可直接打开的 HTML')
    parser.add_argument(
        '--output-root', type=Path,
        help=(
            '成片输出根目录。未显式传入时：若 episode 配置位于 '
            'ROOT/episodes/<任意目录>/episode.json，则直接输出到该配置所在目录；'
            '否则回退到 ROOT/episodes/<id>。显式传入 <root> 时输出到 <root>/<id>'
        ),
    )
    args = parser.parse_args()
    try:
        episode_path = args.episode.resolve()
        plan = make_plan(json.loads(episode_path.read_text(encoding='utf-8')))
        if args.output_root is not None:
            output = args.output_root.resolve() / plan['id']
        else:
            episodes_root = (ROOT / 'episodes').resolve()
            config_parent = episode_path.parent
            if config_parent.parent == episodes_root:
                # 配置位于 ROOT/episodes/<任意目录>/episode.json（含 legacy
                # <id> 目录与中文目录名）：直接复用该目录输出，id 仍是
                # JSON/MP4 基名。
                output = config_parent
            else:
                # 配置在其他位置：回退到 legacy ROOT/episodes/<id>
                output = episodes_root / plan['id']
        output.mkdir(parents=True, exist_ok=True)
        print(f"{plan['title']} · {plan['duration']:g} 秒", flush=True)
        with tempfile.TemporaryDirectory(prefix='episode-', dir=output) as scratch:
            staging = Path(scratch)
            page = staging / 'index.html'
            write_html(plan, page)
            if not args.preview:
                render(plan, staging)
                filename = f"{plan['id']}.mp4"
                (staging / filename).replace(output / filename)
                print(output / filename)
            page.replace(output / 'index.html')
            print(output / 'index.html')
    except (KeyError, TypeError, ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'生成失败：{error}\n')


if __name__ == '__main__':
    main()
