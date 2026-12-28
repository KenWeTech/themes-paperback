from base64 import b64encode
from zipfile import ZIP_DEFLATED, ZipFile
from colorsys import hls_to_rgb, rgb_to_hls
from copy import deepcopy
import json
import math
import shutil
import sys
from html import escape
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path(sys.argv[1]).resolve()
ROLES = {'accentColor': 'Accent', 'backgroundColor': 'Background', 'foregroundColor': 'Surface', 'titleTextColor': 'Title', 'bodyTextColor': 'Text', 'subtitleTextColor': 'Secondary text', 'accentTextColor': 'Accent text', 'borderColor': 'Border'}
VARIANTS = {'standard': 'Standard', 'bdm': 'Black Dark Mode', 'bam': 'Black All Modes'}
NATIVE_ROLES = {
    'accent': 'accentColor', 'primary': 'accentColor',
    'background': 'backgroundColor', 'foreground': 'foregroundColor',
    'border': 'borderColor', 'text': 'bodyTextColor',
    'textSecondary': 'subtitleTextColor', 'textTertiary': 'supertitleTextColor',
    'secondary': 'buttonNormalBackgroundColor', 'overlay': 'overlayColor',
    'separator': 'separatorColor',
}
STATUS_HUES = {'success': (140, 100, 170), 'warning': (42, 30, 58), 'error': (0, -20, 15)}
NATIVE_PREVIEW = {'accentColor': 'accent', 'backgroundColor': 'background', 'foregroundColor': 'foreground', 'titleTextColor': 'text', 'bodyTextColor': 'text', 'subtitleTextColor': 'textSecondary', 'accentTextColor': 'primaryText', 'borderColor': 'border'}
CHANNELS = ('red', 'green', 'blue')


def rgba(rgb, alpha=1):
    return dict(zip((*CHANNELS, 'alpha'), (*(round(min(1, max(0, v)), 6) for v in rgb), alpha)))


def rgb(value):
    return tuple(value[k] for k in CHANNELS)


def mix(a, b, amount):
    return rgba(tuple(x + (y - x) * amount for x, y in zip(rgb(a), rgb(b))))


def composite(fill, base):
    return mix(base, fill, fill['alpha'])


def luminance(value):
    return sum(w * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)
               for w, v in zip((.2126, .7152, .0722), rgb(value)))


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def readable(preferred, background, alternatives=()):
    for candidate in (preferred, *alternatives):
        if contrast(composite(candidate, background), background) >= 4.5:
            return deepcopy(candidate)
    h, light, saturation = rgb_to_hls(*rgb(preferred))
    for step in range(1, 1001):
        for level in (light - step / 1000, light + step / 1000):
            if 0 <= level <= 1:
                candidate = rgba(hls_to_rgb(h, level, saturation))
                if contrast(candidate, background) >= 4.5:
                    return candidate
    return max((rgba((0, 0, 0)), rgba((1, 1, 1))), key=lambda c: contrast(c, background))


def hue_offset(a, b):
    return (a - b + 180) % 360 - 180


def status_color(role, colors, background):
    center, low, high = STATUS_HUES[role]
    candidates = []
    for key in ('accentColor', 'foregroundColor', 'backgroundColor', 'titleTextColor', 'subtitleTextColor', 'supertitleTextColor'):
        value = colors[key]
        hue, light, saturation = rgb_to_hls(*rgb(value))
        shifted = center + hue_offset(hue * 360, center)
        if low <= shifted <= high and saturation >= .35 and .18 <= light <= .85:
            candidates.append((value, abs(shifted - center) / (0.5 + saturation) + 30 * abs(light - .5)))
    if candidates:
        base = min(candidates, key=lambda pair: pair[1])[0]
        return readable(base, background)
    hue, _, saturation = rgb_to_hls(*rgb(colors['accentColor']))
    # Harmonize with the accent while retaining recognizable status hues.
    shift = max(-12, min(12, hue_offset(hue * 360, center) * .18))
    hue = max(low, min(high, center + shift)) % 360
    saturation = .55 + .20 * saturation
    base = rgba(hls_to_rgb(hue / 360, .38 if luminance(background) > .35 else .60, saturation))
    return readable(base, background)


def convert_native(data):
    native = {key: deepcopy(data[source]) for key, source in NATIVE_ROLES.items()}
    for key in ('primaryText', 'secondaryText', 'tertiary', 'tertiaryText', 'success', 'warning', 'error', 'alert', 'alertText'):
        native[key] = {}
    for mode in ('lightColor', 'darkColor'):
        colors = {key: value[mode] for key, value in data.items() if isinstance(value, dict) and mode in value}
        bg = native['background'][mode]
        text = colors['bodyTextColor']
        alternatives = (text, colors['titleTextColor'], colors['accentTextColor'], colors['buttonSelectedTextColor'])
        native['primaryText'][mode] = readable(colors['accentTextColor'], native['primary'][mode], alternatives)
        secondary_bg = composite(native['secondary'][mode], bg)
        native['secondaryText'][mode] = readable(colors['buttonNormalTextColor'], secondary_bg, alternatives)
        tertiary = deepcopy(bg)
        if rgb(bg) != (0, 0, 0):
            h, light, saturation = rgb_to_hls(*rgb(bg))
            surface_light = rgb_to_hls(*rgb(colors['foregroundColor']))[1]
            level = light + (surface_light - light) * .25
            if abs(level - light) < .025:
                level = light + (-.025 if light >= .5 else .025)
            tertiary = rgba(hls_to_rgb(h, min(1, max(0, level)), saturation), bg['alpha'])
        native['tertiary'][mode] = tertiary
        native['tertiaryText'][mode] = readable(colors['supertitleTextColor'], tertiary, alternatives)
        for role in STATUS_HUES:
            native[role][mode] = status_color(role, colors, bg)
        native['alert'][mode] = deepcopy(native['error'][mode])
        native['alertText'][mode] = readable(colors['accentTextColor'], native['alert'][mode], alternatives)
    for colors in native.values():
        for mode in ('lightColor', 'darkColor'):
            color(colors[mode])
    return {**{key: deepcopy(data[key]) for key in ('description', 'creator') if key in data}, **native}


def color(value):
    channels = [value[k] for k in ('red', 'green', 'blue', 'alpha')]
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in channels):
        raise ValueError(f'Invalid RGBA values: {channels}')
    return '#' + ''.join(f'{int(v * 255 + 0.5):02X}' for v in channels[:3]) + (f'{int(channels[3] * 255 + 0.5):02X}' if channels[3] != 1 else '')


def palette(data, roles=None):
    roles = roles or {role: role for role in ROLES}
    return {mode: {role: color(data[source][f'{mode}Color']) for role, source in roles.items()} for mode in ('light', 'dark')}


def variant(path):
    if 'Black_Dark_Mode' in path.parts or '-BDM-' in path.name:
        return 'bdm'
    if 'Black_All_Modes' in path.parts or '-BAM-' in path.name:
        return 'bam'
    return 'standard'


def display_name(filename):
    name = filename.removesuffix('.pbcolors').removesuffix('-Paperback')
    for suffix in ('-BDM', '-BAM', '-Theme'):
        name = name.removesuffix(suffix)
    return name.replace('-', ' ').replace('_', ' ')


def preview(colors, mode, version):
    style = ';'.join(f'--{role}:{value}' for role, value in colors.items())
    return f'''<div class="preview" data-mode="{mode}" data-pb-version="{version}" style="{style}"{' hidden' if mode == 'light' or version == '09' else ''}>
      <div class="mini-app"><div class="mini-bar"><span>Library</span><span class="mini-accent">●</span></div><div class="mini-body"><div class="mini-cover"><span>▤</span></div><div><strong>Title preview</strong><small>Secondary text</small><span class="mini-button">Read</span></div></div></div>
      <div class="swatches">{''.join(f'<span class="swatch" style="--swatch:{value}" title="{escape(ROLES[role])}: {value}"><i></i></span>' for role, value in colors.items() if role in ('accentColor','backgroundColor','foregroundColor','bodyTextColor','subtitleTextColor'))}</div>
    </div>'''


def main():
    if OUTPUT == ROOT or ROOT in OUTPUT.parents and OUTPUT.name != 'site':
        raise SystemExit('Use a separate build directory or the temporary site directory.')
    if OUTPUT.exists():
        raise SystemExit(f'Output already exists: {OUTPUT}. Use a fresh output directory.')
    OUTPUT.mkdir(parents=True)
    themes = []
    payloads = {}
    for path in sorted(ROOT.glob('**/*.pbcolors')):
        rel = path.relative_to(ROOT)
        if any(part.startswith('.') or part in ('site', 'node_modules') for part in rel.parts):
            continue
        if rel.parts[0] == '0.9':
            continue
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        dest = OUTPUT / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
        native = convert_native(data)
        native_rel = Path('0.9') / rel
        native_dest = OUTPUT / native_rel
        native_dest.parent.mkdir(parents=True, exist_ok=True)
        native_dest.write_text(json.dumps(native, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')
        for published, relative in ((dest, rel), (native_dest, native_rel)):
            payloads[quote(relative.as_posix(), safe='/')] = b64encode(published.read_bytes()).decode('ascii')
            with ZipFile(published.with_suffix('.zip'), 'w', ZIP_DEFLATED) as archive:
                archive.write(published, published.name)
        themes.append({'path': rel.as_posix(), 'filename': path.name, 'folder': rel.parts[0] if len(rel.parts)>1 else 'Uncategorized', 'name': display_name(path.name), 'variant': variant(rel), 'description': data.get('description', ''), 'creator': data.get('creator', ''), 'colors': palette(data), 'nativePath': native_rel.as_posix(), 'nativeColors': palette(native, NATIVE_PREVIEW)})
    if not themes:
        raise SystemExit('No themes found.')
    groups = {}
    for item in themes:
        groups.setdefault(item['folder'], []).append(item)
    sections = []
    for folder, items in sorted(groups.items(), key=lambda pair: pair[0].casefold()):
        cards = []
        for item in sorted(items, key=lambda t: (t['name'].casefold(), list(VARIANTS).index(t['variant']))):
            name = escape(item['name']); filename = escape(item['filename']); kind = VARIANTS[item['variant']]
            search = escape(' '.join((folder.replace('_',' '), item['name'], item['filename'], kind, item['variant'])).casefold(), quote=True)
            cards.append(f'''<article class="theme" data-search="{search}" data-variant="{item['variant']}"><div class="theme-heading"><div><h3>{name}</h3><span class="variant">{kind}</span></div><a class="download" href="{quote(item['path'], safe='/')}" data-href-08="{quote(item['path'], safe='/')}" data-href-09="{quote(item['nativePath'], safe='/')}" download="{filename}" aria-label="Download {name}, {kind}">Download <span aria-hidden="true">↓</span></a></div>{preview(item['colors']['dark'],'dark','08')}{preview(item['colors']['light'],'light','08')}{preview(item['nativeColors']['dark'],'dark','09')}{preview(item['nativeColors']['light'],'light','09')}<details class="file"><summary>Theme file</summary><code>{filename}</code><div class="file-actions"><button type="button" class="share-theme" hidden>Share theme</button><a class="zip-download" href="{quote(str(Path(item['path']).with_suffix('.zip')), safe='/')}" data-href-08="{quote(str(Path(item['path']).with_suffix('.zip')), safe='/')}" data-href-09="{quote(str(Path(item['nativePath']).with_suffix('.zip')), safe='/')}" download="{escape(Path(item['filename']).with_suffix('.zip').name)}">Download ZIP</a></div><p class="share-status" role="status" hidden></p></details></article>''')
        sections.append(f'''<section class="family"><div class="family-title"><h2>{escape(folder.replace('_',' '))}</h2><span>{len(items)} {'variant' if len(items)==1 else 'variants'}</span></div><div class="theme-grid">{''.join(cards)}</div></section>''')
    template = (ROOT / '.github' / 'themes-page.html').read_text(encoding='utf-8')
    for key, val in {'{{CATALOG}}': ''.join(sections), '{{COUNT}}': str(len(themes)), '{{FAMILIES}}': str(len(groups)), '{{PAYLOADS}}': json.dumps(payloads, separators=(',', ':')).replace('<', '\\u003c')}.items():
        template = template.replace(key, val)
    (OUTPUT / 'index.html').write_text(template, encoding='utf-8')
    (OUTPUT / 'themes.json').write_text(json.dumps(themes, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    (OUTPUT / '.nojekyll').touch()
    print(f'Published {len(themes)} themes per version ({2 * len(themes)} downloads) across {len(groups)} families.')


if __name__ == '__main__':
    main()
