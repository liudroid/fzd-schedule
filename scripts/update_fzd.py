#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""樊振东·杜塞尔多夫 2026-27 德甲/欧冠赛程自动更新（GitHub Actions 用，零依赖）

数据源：
  1. 杜塞尔多夫俱乐部官网 https://www.borussia-duesseldorf.com/profis/spielplan/
     - table 0: TTBL 德甲 22 轮（轮次/场地/日期/时间/主客/比分）
     - table 1: TTCL 欧冠（1/8、1/4、半决赛、决赛……全部轮次行）
  2. fzd1.com 赛程页 HTML（未来场次「樊振东出战」标记：h2 > span.tnum 日期 + fzd-schedule-playing）

历史场次出战标记（fzd1 2026-12-17 快照 + TTBL 官方出场名单 R10）硬编码于 HIST_PLAYED。

策略：已完赛且基线已带比分的事件原样保留（保住手工信息）；未赛场次每次重新生成；
新轮次自动追加。产出 fzd-dusseldorf-2026-27.ics；有变化时写 .changed 与 changes.txt
（首行为 commit 标题），无变化静默退出。
"""
import datetime
import os
import re
import sys
import urllib.request

BORUSSIA_URL = 'https://www.borussia-duesseldorf.com/profis/spielplan/'
FZD1_URL = 'https://fzd1.com/zh-CN/schedule/'
ICS_NAME = 'fzd-dusseldorf-2026-27.ics'
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36'}

WEEK_CN = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
GER_WD = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So']

# ---- 队名/场馆中文映射（显式表）----
TEAM_CN = {
    'Borussia Düsseldorf': '杜塞尔多夫',
    'TTC OE Bad Homburg': '巴特洪堡',
    'TSV Bad Königshofen': '柯尼西斯霍芬',
    'SV Werder Bremen': '云达不来梅',
    'TTC Schwalbe Bergneustadt': '贝格诺伊施塔特',
    'Post SV Mühlhausen': '米尔豪森',
    'BV Borussia Dortmund': '多特蒙德',
    'BV Borussia 09 Dortmund': '多特蒙德',
    'TTC Zugbrücke Grenzau': '格伦曹',
    'ASC Grünwettersbach': '格伦韦特尔斯巴赫',
    '1.FC Saarbrücken-TT': '萨尔布吕肯',
    '1. FC Saarbrücken-TT': '萨尔布吕肯',
    'TTC RhönSprudel Fulda-Maberzell': '富尔达',
    'TTC Rhönsprudel Fulda-Maberzell': '富尔达',
    'TTF Liebherr Ochsenhausen': '奥克森豪森',
    'AS Pontoise Cergy TT (FRA)': '蓬图瓦兹-塞尔吉',
}
# 客场城市（Ort == auswärts 时用）
AWAY_CITY = {
    'TTC OE Bad Homburg': '巴特洪堡（德国）',
    'TSV Bad Königshofen': '柯尼西斯霍芬（德国）',
    'SV Werder Bremen': '不来梅（德国）',
    'TTC Schwalbe Bergneustadt': '贝格诺伊施塔特（德国）',
    'Post SV Mühlhausen': '米尔豪森（德国）',
    'BV Borussia Dortmund': '多特蒙德（德国）',
    'BV Borussia 09 Dortmund': '多特蒙德（德国）',
    'TTC Zugbrücke Grenzau': '格伦曹（德国）',
    'ASC Grünwettersbach': '格伦韦特尔斯巴赫（德国）',
    '1.FC Saarbrücken-TT': '萨尔布吕肯（德国）',
    'TTC RhönSprudel Fulda-Maberzell': '富尔达（德国）',
    'TTC Rhönsprudel Fulda-Maberzell': '富尔达（德国）',
    'TTF Liebherr Ochsenhausen': '奥克森豪森（德国）',
    'AS Pontoise Cergy TT (FRA)': '蓬图瓦兹（法国）',
}
HOME_VENUE_CN = {
    'Mitsubishi Electric Halle': 'Mitsubishi Electric Halle，杜塞尔多夫',
    'ARAG CenterCourt': 'ARAG CenterCourt，杜塞尔多夫',
    'CASTELLO Düsseldorf': 'CASTELLO Düsseldorf，杜塞尔多夫',
    'Hessenhalle, Alsfeld': 'Hessenhalle，Alsfeld（德国）',
    'Kampa-Halle, Minden': 'Kampa-Halle，Minden（德国）',
}
# 特定客场已知具体场馆
AWAY_VENUE = {('10', 'TTC RhönSprudel Fulda-Maberzell'): 'Hubtex-Arena，富尔达（德国）'}

# 欧冠轮次名 → 中文 + UID 后缀
TTCL_ROUND = {
    'Achtelfinale Hinspiel': ('1/8决赛首回合', 'ecl16-h'),
    'Achtelfinale Rückspiel': ('1/8决赛次回合', 'ecl16-r'),
    'Viertelfinale Hinspiel': ('1/4决赛首回合', 'ecl-qf-h'),
    'Viertelfinale Rückspiel': ('1/4决赛次回合', 'ecl-qf-r'),
    'Halbfinale Hinspiel': ('半决赛首回合', 'ecl-sf-h'),
    'Halbfinale Rückspiel': ('半决赛次回合', 'ecl-sf-r'),
    'Halbfinale': ('半决赛', 'ecl-sf'),
    'Finale': ('决赛', 'ecl-final'),
}

# 历史场次樊振东出战标记（2026-12-17 fzd1 快照；R10 为 TTBL 官方出场名单）
HIST_PLAYED = {
    'r01': True, 'r02': True, 'r03': True, 'r04': True, 'r05': False,
    'r06': True, 'r07': False, 'r08': True, 'r09': True, 'r10': False,
    'ecl16-h': False,
}
# 历史场次描述里的定制备注（保持基线信息不丢失）
HIST_NOTE = {
    'r10': '（官方出场名单：凯尔贝里、贾哈、奥恰洛夫、李永胤、孟庆宇）',
    'r15': '本场已由原定 14:00 改期至 16:00（Reservix 官方售票页标注）',
    'ecl16-r': '首回合客场 3:1 领先，此役晋级即进 1/4 决赛',
}
RESCHED_NOTE = 'r15'  # 持久改期备注的 UID 集合见 HIST_NOTE


def esc(s):
    return (s.replace('\\', '\\\\').replace(';', '\\;')
             .replace(',', '\\,').replace('\n', '\\n'))


def fold(line):
    b = line.encode('utf-8')
    if len(b) <= 75:
        return [line]
    parts, cur, cur_len, limit = [], '', 0, 75
    for ch in line:
        n = len(ch.encode('utf-8'))
        if cur_len + n > limit:
            parts.append(cur)
            cur, cur_len, limit = '', 0, 74
        cur += ch
        cur_len += n
    if cur:
        parts.append(cur)
    return [parts[0]] + [' ' + p for p in parts[1:]]


def eu_dst_offset(d):
    """德国当日是否夏令时：3月最后周日起，10月最后周日止（按天粒度足够）"""
    def last_sunday(y, m):
        import calendar
        wd, days = calendar.monthrange(y, m)
        return days - (wd + days - 1) % 7
    if d >= datetime.date(d.year, 3, last_sunday(d.year, 3)) and \
       d < datetime.date(d.year, 10, last_sunday(d.year, 10)):
        return 2, 'CEST'
    return 1, 'CET'


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode('utf-8', 'ignore')


def clean(c):
    c = re.sub(r'<[^>]+>', ' ', c)
    c = c.replace('\\n', ' ').replace('\\t', ' ').replace('&nbsp;', ' ')
    return re.sub(r'\s+', ' ', c).strip()


# ---------------- 解析俱乐部官网 ----------------
def parse_borussia(html):
    tables = re.findall(r'<table[^>]*>.*?</table>', html, re.S)
    if len(tables) < 2:
        raise RuntimeError('borussia page: expected >=2 tables, got %d' % len(tables))
    rows = re.findall(r'<tr[^>]*>(.*?)</tr>', tables[0], re.S)
    ttbl = []
    for r in rows[1:]:
        cells = [clean(c) for c in re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', r, re.S)]
        if len(cells) < 8 or not cells[0].isdigit():
            continue
        ttbl.append({
            'round': int(cells[0]), 'ort': cells[1], 'tag': cells[2],
            'date': cells[3], 'time': cells[4], 'home': cells[5],
            'away': cells[6], 'result': None if ':' not in cells[7] else cells[7],
        })
    rows = re.findall(r'<tr[^>]*>(.*?)</tr>', tables[1], re.S)
    ttcl = []
    for r in rows[1:]:
        cells = [clean(c) for c in re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', r, re.S)]
        if len(cells) < 7:
            continue
        name = cells[0]
        if name not in TTCL_ROUND:
            print('WARN unknown TTCL round name: %r' % name, file=sys.stderr)
            continue
        ttcl.append({
            'stage': TTCL_ROUND[name][0], 'uid': TTCL_ROUND[name][1],
            'tag': cells[1], 'date': cells[2], 'time': cells[3],
            'home': cells[4], 'away': cells[5],
            'result': None if len(cells) < 7 or ':' not in cells[6] else cells[6],
        })
    return ttbl, ttcl


# ---------------- 解析 fzd1 出战标记 ----------------
def parse_fzd1_playing(html):
    """返回 {北京日期: True(樊振东出战)}，只取带 fzd-schedule-playing 的日期"""
    out = {}
    for m in re.finditer(r'<h2[^>]*>(.*?)</h2>', html, re.S):
        seg = m.group(1)
        dm = re.search(r'class="tnum">\s*(\d{4})年(\d{1,2})月(\d{1,2})日', seg)
        if not dm:
            continue
        d = datetime.date(int(dm.group(1)), int(dm.group(2)), int(dm.group(3)))
        out[d] = 'fzd-schedule-playing' in seg
    return {d: v for d, v in out.items() if v}


# ---------------- 事件生成 ----------------
def build_events(ttbl, ttcl, playing_map):
    events = []
    # 德甲
    for g in ttbl:
        is_home = g['home'] == 'Borussia Düsseldorf'
        opp_name = g['away'] if is_home else g['home']
        opp_cn = TEAM_CN.get(opp_name, opp_name)
        uid = 'fzd-bor-202627-r%02d@teleagent' % g['round']
        dd, mm, yy = g['date'].split('.')
        d = datetime.date(int(yy), int(mm), int(dd))
        hh, mi = g['time'].split(':')
        off, tzname = eu_dst_offset(d)
        local = datetime.datetime(d.year, d.month, d.day, int(hh), int(mi))
        utc = local - datetime.timedelta(hours=off)
        bj = utc + datetime.timedelta(hours=8)
        if g['ort'] == 'auswärts':
            loc = AWAY_VENUE.get((str(g['round']), opp_name)) or AWAY_CITY.get(opp_name, opp_name + '（德国）')
        else:
            loc = HOME_VENUE_CN.get(g['ort'], g['ort'] + '，杜塞尔多夫')
        if g['round'] <= 10 or (g['result'] and not is_home):
            pass
        played = HIST_PLAYED.get('r%02d' % g['round'])
        if played is None:
            played = playing_map.get(bj.date())  # 未来场次看 fzd1
        fzd_line = ('樊振东出战（已确认）' if played else '樊振东出战与否待俱乐部确认') \
            if not g['result'] else None
        events.append({
            'uid': uid, 'round': g['round'], 'comp': '德甲', 'utc': utc, 'local': local,
            'tzname': tzname, 'is_home': is_home, 'opp_cn': opp_cn, 'venue': loc,
            'result': g['result'], 'fzd_line': fzd_line,
            'note': HIST_NOTE.get('r%02d' % g['round']),
            'summary_prefix': '',
            'comp_cn': '德甲（TTBL）2026-27 常规赛 第%d轮' % g['round'],
        })
    # 欧冠：按轮次配对，给次回合加首回合比分备注
    first_leg = {}
    for g in ttcl:
        if g['result'] and g['stage'].endswith('首回合'):
            first_leg[g['stage'].replace('首回合', '')] = g['result']
    for g in ttcl:
        is_home = g['home'] == 'Borussia Düsseldorf'
        opp_name = g['away'] if is_home else g['home']
        opp_cn = TEAM_CN.get(opp_name, opp_name)
        uid = 'fzd-bor-202627-%s@teleagent' % g['uid']
        dd, mm, yy = g['date'].split('.')
        d = datetime.date(int(yy), int(mm), int(dd))
        hh, mi = g['time'].split(':')
        off, tzname = eu_dst_offset(d)
        local = datetime.datetime(d.year, d.month, d.day, int(hh), int(mi))
        utc = local - datetime.timedelta(hours=off)
        bj = utc + datetime.timedelta(hours=8)
        loc = 'ARAG CenterCourt，杜塞尔多夫' if is_home else AWAY_CITY.get(opp_name, opp_name)
        note = None
        if g['stage'].endswith('次回合'):
            base = g['stage'].replace('次回合', '')
            fr = first_leg.get(base)
            if fr:
                hs, as_ = [int(x) for x in re.findall(r'\d+', fr)]
                away_win = (hs < as_)
                note = '首回合客场 %d:%d %s' % (hs, as_, '领先' if away_win else '落后')
        played = HIST_PLAYED.get(g['uid'])
        if played is None:
            played = playing_map.get(bj.date())
        fzd_line = None
        if not g['result']:
            fzd_line = '樊振东出战（已确认）' if played else '樊振东出战与否待俱乐部确认'
            if g['uid'] == 'ecl16-r' and played:
                fzd_line = '樊振东出战（已确认 · 新赛季欧冠首秀）'
        events.append({
            'uid': uid, 'round': None, 'comp': '欧冠', 'utc': utc, 'local': local,
            'tzname': tzname, 'is_home': is_home, 'opp_cn': opp_cn, 'venue': loc,
            'result': g['result'], 'fzd_line': fzd_line,
            'note': HIST_NOTE.get(g['uid']) or note,
            'summary_prefix': '【欧冠】',
            'comp_cn': '欧冠（ETTU Champions League）2026-27 · %s' % g['stage'],
        })
    events.sort(key=lambda e: e['utc'])
    return events


def render_event(e, now_utc):
    end = e['utc'] + datetime.timedelta(hours=2, minutes=30)
    bj = e['utc'] + datetime.timedelta(hours=8)
    summary = e['summary_prefix'] + ('杜塞尔多夫 vs ' if e['is_home'] else '杜塞尔多夫 @ ') + e['opp_cn']
    desc = [
        e['comp_cn'] + ' · ' + ('主场' if e['is_home'] else '客场'),
        '杜塞尔多夫 ' + ('vs' if e['is_home'] else '@') + ' ' + e['opp_cn'],
    ]
    if e['fzd_line']:
        desc.append(e['fzd_line'])
    desc.append('北京时间：%d年%d月%d日 %02d:%02d（%s）' % (
        bj.year, bj.month, bj.day, bj.hour, bj.minute, WEEK_CN[bj.weekday()]))
    desc.append('德国时间：%d年%d月%d日（%s）%02d:%02d %s' % (
        e['local'].year, e['local'].month, e['local'].day, GER_WD[e['local'].weekday()],
        e['local'].hour, e['local'].minute, e['tzname']))
    desc.append('场馆：' + e['venue'])
    if e['note']:
        desc.append(e['note'])
    if e['result']:
        hs, as_ = [int(x) for x in re.findall(r'\d+', e['result'])]
        # 官网结果格式 "主队分 : 客队分"，输出保持基线同款：主队名 X:Y 客队名（杜塞尔多夫主/客场胜）
        desc.append('结果：%s %d:%d %s（杜塞尔多夫%s胜）' % (
            ('杜塞尔多夫' if e['is_home'] else e['opp_cn']),
            hs if e['is_home'] else as_,
            as_ if e['is_home'] else hs,
            ('杜塞尔多夫' if not e['is_home'] else e['opp_cn']),
            '主' if e['is_home'] else '客场'))
    lines = [
        'BEGIN:VEVENT',
        'UID:' + e['uid'],
        'DTSTAMP:' + now_utc,
        'DTSTART:%s' % e['utc'].strftime('%Y%m%dT%H%M%SZ'),
        'DTEND:%s' % end.strftime('%Y%m%dT%H%M%SZ'),
        'SUMMARY:' + esc(summary),
        'LOCATION:' + esc(e['venue']),
        'DESCRIPTION:' + esc('\n'.join(desc)),
        'URL:https://www.borussia-duesseldorf.com/profis/spielplan/',
        'STATUS:CONFIRMED',
        'TRANSP:TRANSPARENT',
        'END:VEVENT',
    ]
    out = []
    for l in lines:
        out.extend(fold(l))
    return out


def unfold(text):
    """RFC5545 折行展开，返回逻辑行列表"""
    lines, cur = [], ''
    for line in text.split('\r\n'):
        if line.startswith(' ') and cur:
            cur += line[1:]
        else:
            if cur:
                lines.append(cur)
            cur = line
    if cur:
        lines.append(cur)
    return lines


def extract_fzd_line(block_lines):
    """从基线事件块 DESCRIPTION 中提取“樊振东…”行（保留已确认出战信息）"""
    for l in unfold('\r\n'.join(block_lines)):
        if l.startswith('DESCRIPTION:'):
            for seg in l[12:].split('\\n'):
                if seg.startswith('樊振东') and '待俱乐部确认' not in seg:
                    return seg
            return None
    return None


def split_events(ics_text):
    """按 VEVENT 切块，返回 [(uid, dtstart_str, block_lines)]"""
    out = []
    cur = None
    for line in ics_text.split('\r\n'):
        if line == 'BEGIN:VEVENT':
            cur = []
        if cur is not None:
            cur.append(line)
        if line == 'END:VEVENT':
            uid = next((l[4:] for l in cur if l.startswith('UID:')), '')
            dt = next((l[8:] for l in cur if l.startswith('DTSTART:')), '')
            out.append((uid, dt, cur))
            cur = None
    return out


def main():
    print('fetching borussia schedule page ...')
    ttbl, ttcl = parse_borussia(fetch(BORUSSIA_URL))
    print('TTBL rounds: %d, TTCL matches: %d' % (len(ttbl), len(ttcl)))
    playing = {}
    try:
        print('fetching fzd1 ...')
        playing = parse_fzd1_playing(fetch(FZD1_URL))
        print('fzd1 playing-marked dates: %d' % len(playing))
    except Exception as ex:
        print('WARN fzd1 fetch failed: %s' % ex, file=sys.stderr)

    events = build_events(ttbl, ttcl, playing)
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')

    baseline_blocks = {}
    if os.path.exists(ICS_NAME):
        with open(ICS_NAME, encoding='utf-8', newline='') as f:
            for uid, dt, block in split_events(f.read()):
                baseline_blocks[uid] = (dt, block)
        print('baseline events loaded: %d' % len(baseline_blocks))

    # 混合策略：已完赛且基线带"结果"行 → 原样保留基线块
    out_lines = [
        'BEGIN:VCALENDAR', 'VERSION:2.0',
        'PRODID:-//TeleAgent//FZD Borussia Duesseldorf 2026-27 Schedule//CN',
        'CALSCALE:GREGORIAN', 'METHOD:PUBLISH',
    ]
    out_lines.extend(fold('X-WR-CALNAME:樊振东·杜塞尔多夫 2026-27 德甲/欧冠赛程'))
    out_lines.extend(fold(
        'X-WR-CALDESC:德国乒乓球甲级联赛（TTBL）2026-27赛季杜塞尔多夫俱乐部常规赛全部22轮，'
        '以及欧冠（ETTU Champions League）各轮次。樊振东2026年7月由萨尔布吕肯转会杜塞尔多夫。'
        '时间按UTC写入，导入后自动显示为本地时间（含北京时间）。'
        '本日历由 GitHub Actions 每日自动更新（对阵/时间/比分/新增轮次）。'
        '德甲Final4季后赛及后续欧冠轮次待官方确定后自动收录；德国杯未纳入。'))
    out_lines.append('X-WR-TIMEZONE:Asia/Shanghai')

    changes, kept_kept = [], 0
    final = []  # (sortkey, lines)
    seen_uids = set()
    for e in events:
        seen_uids.add(e['uid'])
        base = baseline_blocks.get(e['uid'])
        # 完赛重新生成时保留基线里已确认的“樊振东出战”标记行
        if base and e['result']:
            keep = extract_fzd_line(base[1])
            if keep and not e['fzd_line']:
                e['fzd_line'] = keep
        # 基线已带比分 → 事件已定格，原样保留（不受官网比分滞后/修正影响）
        if base and '结果：' in '\n'.join(unfold('\r\n'.join(base[1]))):
            final.append((base[0], base[1]))
            kept_kept += 1
            continue
        new_block = render_event(e, now_utc)
        if base:
            if semantic_diff(new_block, base[1]):
                changes.append(describe_change(e, base[1]))
        else:
            changes.append('新增：' + desc_short(e) + '（北京时间 %d-%02d-%02d %02d:%02d）' % (
                (e['utc'] + datetime.timedelta(hours=8)).year, (e['utc'] + datetime.timedelta(hours=8)).month,
                (e['utc'] + datetime.timedelta(hours=8)).day, (e['utc'] + datetime.timedelta(hours=8)).hour,
                (e['utc'] + datetime.timedelta(hours=8)).minute))
        final.append((e['utc'].strftime('%Y%m%dT%H%M%SZ'), new_block))

    # 基线里有、但官网本轮没出现的事件（异常情况）：原样保留并告警
    for uid, (dt, block) in baseline_blocks.items():
        if uid not in seen_uids:
            print('WARN baseline event missing from official page, kept as-is: %s' % uid, file=sys.stderr)
            final.append((dt, block))

    for _, block in sorted(final, key=lambda x: x[0]):
        out_lines.extend(block)
    out_lines.append('END:VCALENDAR')

    new_ics = '\r\n'.join(out_lines) + '\r\n'
    with open(ICS_NAME, 'w', encoding='utf-8', newline='') as f:
        f.write(new_ics)

    print('events rendered: %d (kept-from-baseline: %d)' % (len(final), kept_kept))
    if changes:
        title = 'fzd update: %d 处变化' % len(changes)
        with open('changes.txt', 'w', encoding='utf-8') as f:
            f.write(title + '\n')
            for c in changes:
                f.write('- ' + c + '\n')
        with open('.changed', 'w') as f:
            f.write('1')
        print(title)
        for c in changes:
            print(' -', c)
    else:
        print('no changes')


def semantic_diff(new_block, old_block):
    """忽略 DTSTAMP 差异的语义对比"""
    def key(block):
        keep = [l for l in block if not l.startswith('DTSTAMP:')]
        return '\r\n'.join(keep)
    return key(new_block) != key(old_block)


def normalize_for_diff(text):
    return text


def desc_short(e):
    return e['comp_cn'] + ' ' + ('杜塞尔多夫 vs ' if e['is_home'] else '杜塞尔多夫 @ ') + e['opp_cn']


def describe_change(e, old_block):
    old_desc = ''
    for l in unfold('\r\n'.join(old_block)):
        if l.startswith('DESCRIPTION:'):
            old_desc = l[12:]
    new_has_result = bool(e['result'])
    old_has_result = '结果：' in old_desc
    if new_has_result and not old_has_result:
        pts = re.findall(r'\d+', e['result'])
        return '比分：%s %s（%s）' % (
            desc_short(e), e['result'].replace(' ', ''),
            '杜塞尔多夫胜' if ((int(pts[0]) > int(pts[1])) == e['is_home']) else '杜塞尔多夫负')
    if '结果：' not in old_desc and not new_has_result:
        return '信息更新：%s' % desc_short(e)
    return '信息更新：%s' % desc_short(e)


if __name__ == '__main__':
    main()
