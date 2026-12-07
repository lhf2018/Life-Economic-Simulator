"""中国官方统计数据：异步抓取、缓存与状态管理。

数据频率说明：
- 居民收入/消费支出：年度（次年 1 月发布）
- 城镇单位平均工资：年度（次年 5 月发布）
- 分年龄失业率：月度（次月发布，本项目保留最近一次快照）
- 住户存款：月度/季度（本项目尝试抓取新闻口径）

抓取失败时保留上一次成功快照，页面不会因为网络问题不可用。
"""
import html as html_lib
import json
import os
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, 'data')
BASELINE_PATH = os.path.join(DATA_DIR, 'china_stats.json')
CACHE_DIR = os.path.join(BASE_DIR, 'instance')
CACHE_PATH = os.path.join(CACHE_DIR, 'china_stats.json')

REFRESH_HOURS = float(os.environ.get('CHINA_DATA_REFRESH_HOURS', '24'))
STALE_HOURS = float(os.environ.get('CHINA_DATA_STALE_HOURS', '168'))

INCOME_URL = 'https://www.cnfin.com/hg-lb/detail/20260119/4367558_1.html'
WAGE_URL = 'https://www.stats.gov.cn/xxgk/sjfb/zxfb2020/202605/t20260515_1963707.html'
DEPOSIT_URL = 'https://finance.sina.cn/2026-01-23/detail-inhihsry1020249.d.html'

DEFAULT_STATS = {
    'national_income': 43377,
    'urban_income': 56502,
    'urban_consumption': 35869,
    'national_income_median': 36231,
    'non_private_wage': 129441,
    'private_wage': 71590,
    'wage_info_tech': 248752,
    'wage_finance': 211164,
    'wage_manufacturing': 113594,
    'wage_education': 133539,
    'wage_healthcare': 146266,
    'private_info_tech': 128166,
    'youth_unemployment': 0.165,
    'unemployment_25_29': 0.069,
    'unemployment_30_59': 0.039,
    'urban_unemployment': 0.052,
    'life_expectancy': 79.25,
    'deposits_per_capita': 118900
}

SOURCE_DEFS = [
    {
        'key': 'income', 'label': '居民收入与消费支出', 'publisher': '国家统计局', 'url': INCOME_URL, 'frequency': '年度',
        'note': '2025 年全国居民人均可支配收入 43,377 元；城镇居民 56,502 元；城镇居民人均消费支出 35,869 元；全国居民人均可支配收入中位数 36,231 元。'
    },
    {
        'key': 'wages', 'label': '城镇单位就业人员平均工资', 'publisher': '国家统计局', 'url': WAGE_URL, 'frequency': '年度',
        'note': '2025 年城镇非私营单位年平均工资 129,441 元；信息传输/软件业 248,752 元；金融业 211,164 元；制造业 113,594 元；教育 133,539 元；卫生和社会工作 146,266 元。'
    },
    {
        'key': 'unemployment', 'label': '城镇调查失业率与预期寿命', 'publisher': '国家统计局 / 国家卫生健康委', 'url': 'https://data.stats.gov.cn/easyquery.htm?cn=A01', 'frequency': '月度 / 年度',
        'note': '2025 年全国城镇调查失业率平均值 5.2%；12 月 16–24 岁 16.5%、25–29 岁 6.9%、30–59 岁 3.9%；2025 年人均预期寿命 79.25 岁。'
    },
    {
        'key': 'deposits', 'label': '住户存款与人均存款', 'publisher': '中国人民银行 / 中国经营报', 'url': DEPOSIT_URL, 'frequency': '月度',
        'note': '2025 年末住户存款余额 167.04 万亿元，按全国人口计人均约 11.89 万元。'
    }
]

_lock = threading.RLock()
_state = {
    'stats': deepcopy(DEFAULT_STATS),
    'period': '2025',
    'last_checked': None,
    'last_success': None,
    'last_error': None,
    'running': False,
    'next_refresh': None,
    'sources': {},
    'refresh_interval_hours': REFRESH_HOURS
}
_scheduler_started = False
_scheduler_lock = threading.Lock()


def _now():
    return datetime.now().astimezone()


def _iso_now():
    return _now().isoformat(timespec='seconds')


def _parse_iso(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _source_status(key, ok, error='', checked_at=None, last_success=None):
    return {
        'key': key,
        'ok': bool(ok),
        'error': error or '',
        'checked_at': checked_at or _iso_now(),
        'last_success': last_success
    }


def _default_sources():
    return {
        item['key']: {
            'key': item['key'],
            'label': item['label'],
            'publisher': item['publisher'],
            'url': item['url'],
            'frequency': item['frequency'],
            'note': item.get('note', ''),
            'ok': False,
            'error': '',
            'checked_at': None,
            'last_success': None
        }
        for item in SOURCE_DEFS
    }


def _merge_stats(target, incoming):
    for key, value in incoming.items():
        if key in DEFAULT_STATS and value is not None:
            target[key] = value
    return target


def _apply_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        return
    stats = snapshot.get('stats') or {}
    _merge_stats(_state['stats'], stats)
    _state['period'] = snapshot.get('period') or _state['period']
    _state['last_success'] = snapshot.get('last_success') or snapshot.get('fetched_at')
    _state['last_checked'] = snapshot.get('last_checked') or _state['last_success']
    _state['last_error'] = snapshot.get('last_error')
    _state['sources'] = snapshot.get('sources') or _default_sources()


def _load_snapshot():
    for path in (CACHE_PATH, BASELINE_PATH):
        try:
            if not os.path.exists(path):
                continue
            with open(path, 'r', encoding='utf-8') as handle:
                snapshot = json.load(handle)
            _apply_snapshot(snapshot)
            print('中国数据缓存已加载:', path)
            return
        except Exception as exc:
            print('中国数据缓存读取失败:', path, exc)


def _fetch_text(url, timeout=15):
    request = urllib.request.Request(
        url,
        headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36',
            'Accept-Language': 'zh-CN,zh;q=0.9'
        }
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        charset = response.headers.get_content_charset() or 'utf-8'
        return raw.decode(charset, errors='replace')


def _plain_text(markup):
    text = re.sub(r'<script[\s\S]*?</script>', ' ', markup, flags=re.I)
    text = re.sub(r'<style[\s\S]*?</style>', ' ', text, flags=re.I)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = html_lib.unescape(text)
    return re.sub(r'\s+', ' ', text)


def _to_int(value):
    if value is None:
        return None
    digits = re.sub(r'[^\d]', '', str(value))
    return int(digits) if digits else None


def _parse_income(markup):
    text = _plain_text(markup)
    values = {}
    patterns = {
        'national_income': r'全国居民人均可支配收入\s*([\d,]+)\s*元',
        'urban_income': r'城镇居民人均可支配收入\s*([\d,]+)\s*元',
        'urban_consumption': r'城镇居民人均消费支出\s*([\d,]+)\s*元',
        'national_income_median': r'全国居民人均可支配收入中位数\s*([\d,]+)\s*元'
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text)
        if match:
            values[key] = _to_int(match.group(1))
    period_match = re.search(r'(20\d{2})年', text)
    period = period_match.group(1) if period_match else None
    if not values.get('national_income'):
        raise ValueError('未找到全国居民人均可支配收入')
    return values, period


def _parse_wages(markup):
    text = _plain_text(markup)
    values = {}
    total_match = re.search(r'城镇非私营单位就业人员年平均工资\s*([\d,]+)\s*元', text)
    if not total_match:
        raise ValueError('未找到城镇非私营单位平均工资')
    values['non_private_wage'] = _to_int(total_match.group(1))
    private_total = re.search(r'城镇私营单位就业人员年平均工资\s*([\d,]+)\s*元', text)
    if private_total:
        values['private_wage'] = _to_int(private_total.group(1))
    industry_map = {
        'wage_info_tech': '信息传输、软件和信息技术服务业',
        'wage_finance': '金融业',
        'wage_manufacturing': '制造业',
        'wage_education': '教育',
        'wage_healthcare': '卫生和社会工作'
    }
    for key, label in industry_map.items():
        match = re.search(re.escape(label) + r'\s*([\d,]+)', text)
        if match:
            values[key] = _to_int(match.group(1))
    info_matches = re.findall(r'信息传输、软件和信息技术服务业\s*([\d,]+)', text)
    if len(info_matches) >= 2:
        values['private_info_tech'] = _to_int(info_matches[1])
    period_match = re.search(r'(20\d{2})\s*年城镇单位就业人员年平均工资', text)
    period = period_match.group(1) if period_match else None
    return values, period


def _parse_deposits(markup):
    text = _plain_text(markup)
    match = re.search(r'人均存款达到\s*([\d.]+)\s*万元', text)
    if match:
        return {'deposits_per_capita': int(round(float(match.group(1)) * 10000))}
    return {}


def _write_cache(period):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        payload = {
            'period': period,
            'last_success': _state['last_success'],
            'last_checked': _state['last_checked'],
            'last_error': _state['last_error'],
            'stats': _state['stats'],
            'sources': _state['sources']
        }
        temp = CACHE_PATH + '.tmp'
        with open(temp, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(temp, CACHE_PATH)
    except Exception as exc:
        print('中国数据缓存写入失败:', exc)


def _do_refresh():
    errors = []
    success = False
    new_stats = deepcopy(_state['stats'])
    sources = deepcopy(_state['sources']) or _default_sources()
    period = _state['period']
    checked_at = _iso_now()
    labels = {'income': '收入/消费', 'wages': '平均工资', 'deposits': '住户存款'}
    jobs = {
        'income': lambda: _parse_income(_fetch_text(INCOME_URL)),
        'wages': lambda: _parse_wages(_fetch_text(WAGE_URL)),
        'deposits': lambda: _parse_deposits(_fetch_text(DEPOSIT_URL))
    }

    # 三个官方来源并发拉取，整体耗时取决于最慢的一个
    results = {}
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {key: executor.submit(fn) for key, fn in jobs.items()}
        for key, future in futures.items():
            try:
                results[key] = future.result()
            except Exception as exc:
                results[key] = exc

    for key, result in results.items():
        if isinstance(result, Exception):
            errors.append(labels[key] + '：' + str(result))
            sources[key] = {
                **sources.get(key, {}),
                **_source_status(key, False, str(result), checked_at)
            }
            print('抓取' + labels[key] + '失败:', result)
            continue

        if key == 'income':
            values, found_period = result
            _merge_stats(new_stats, values)
            if found_period:
                period = found_period
        elif key == 'wages':
            values, found_period = result
            _merge_stats(new_stats, values)
            if found_period and not period:
                period = found_period
        else:
            values = result
            if not values:
                errors.append(labels[key] + '：未找到人均存款口径')
                sources[key] = {
                    **sources.get(key, {}),
                    **_source_status(key, False, '未找到人均存款口径', checked_at)
                }
                continue
            _merge_stats(new_stats, values)

        success = True
        sources[key] = {
            **sources.get(key, {}),
            **_source_status(key, True, checked_at=checked_at, last_success=checked_at)
        }

    with _lock:
        _state['last_checked'] = checked_at
        if success:
            _state['stats'] = new_stats
            _state['period'] = period
            _state['last_success'] = checked_at
            _state['last_error'] = '；'.join(errors) if errors else None
        else:
            _state['last_error'] = '；'.join(errors) if errors else '官方数据抓取失败'
        _state['sources'] = sources
        _state['running'] = False
        _state['next_refresh'] = (_now() + timedelta(hours=REFRESH_HOURS)).isoformat(timespec='seconds')
        snapshot_period = _state['period']
    if success:
        _write_cache(snapshot_period)
    print('中国数据刷新完成，成功:', success, '错误:', _state['last_error'])


def refresh_async():
    with _lock:
        if _state['running']:
            return False
        _state['running'] = True
        _state['last_checked'] = _iso_now()
        _state['last_error'] = None
    thread = threading.Thread(target=_do_refresh, daemon=True, name='china-data-refresh')
    thread.start()
    return True


def _is_stale():
    last = _parse_iso(_state.get('last_success'))
    if last is None:
        return True
    return (_now() - last) > timedelta(hours=STALE_HOURS)


def _retry_allowed():
    last_checked = _parse_iso(_state.get('last_checked'))
    if last_checked is None:
        return True
    return (_now() - last_checked) > timedelta(hours=1)


def _scheduler_loop():
    while True:
        time.sleep(300)
        try:
            if _is_stale() and not _state['running'] and _retry_allowed():
                refresh_async()
        except Exception as exc:
            print('中国数据定时任务异常:', exc)


def start_scheduler():
    global _scheduler_started
    with _scheduler_lock:
        if _scheduler_started:
            return
        _scheduler_started = True
    thread = threading.Thread(target=_scheduler_loop, daemon=True, name='china-data-scheduler')
    thread.start()
    if _is_stale():
        refresh_async()


def get_status():
    with _lock:
        return {
            'running': _state['running'],
            'period': _state['period'],
            'last_checked': _state['last_checked'],
            'last_success': _state['last_success'],
            'last_error': _state['last_error'],
            'next_refresh': _state['next_refresh'],
            'refresh_interval_hours': _state['refresh_interval_hours'],
            'note': '基于国家统计局 2025 年居民收入、消费支出、城镇单位工资与失业率校准；可支配收入为税后口径。',
            'stats': deepcopy(_state['stats']),
            'sources': [
                {**item, 'note': next((definition.get('note', '') for definition in SOURCE_DEFS if definition['key'] == item.get('key')), item.get('note', ''))}
                for item in _state['sources'].values()
            ]
        }


def get_stats():
    with _lock:
        return deepcopy(_state['stats'])


def get_period():
    with _lock:
        return _state['period']


_load_snapshot()
