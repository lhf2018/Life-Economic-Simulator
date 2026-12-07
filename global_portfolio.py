"""全球资产配置：多币种资产、汇率换算与组合风险估算。

预期收益/波动是长期模型假设，不是市场预测。
"""
from copy import deepcopy
from math import sqrt

BASE_CURRENCY = 'CNY'

ASSETS = [
    {'key': 'cn_equity', 'label': '中国权益', 'short': 'A股 / 港股', 'currency': 'CNY',
     'expected_return': 0.06, 'volatility': 0.22, 'color': '#e0907f'},
    {'key': 'global_equity', 'label': '全球权益', 'short': '美股 / 发达市场', 'currency': 'USD',
     'expected_return': 0.08, 'volatility': 0.16, 'color': '#8aa4ce'},
    {'key': 'bonds', 'label': '中国债券', 'short': '利率债 / 信用债', 'currency': 'CNY',
     'expected_return': 0.03, 'volatility': 0.05, 'color': '#7fc8b2'},
    {'key': 'gold', 'label': '黄金', 'short': '美元计价', 'currency': 'USD',
     'expected_return': 0.04, 'volatility': 0.15, 'color': '#e3c88f'},
    {'key': 'cash', 'label': '现金 / 存款', 'short': '人民币流动性', 'currency': 'CNY',
     'expected_return': 0.015, 'volatility': 0.01, 'color': '#8b929e'}
]

ASSET_MAP = {asset['key']: asset for asset in ASSETS}
ASSET_ORDER = [asset['key'] for asset in ASSETS]

CORRELATIONS = {
    ('cn_equity', 'global_equity'): 0.45,
    ('cn_equity', 'bonds'): -0.05,
    ('cn_equity', 'gold'): 0.10,
    ('cn_equity', 'cash'): 0.00,
    ('global_equity', 'bonds'): 0.00,
    ('global_equity', 'gold'): 0.15,
    ('global_equity', 'cash'): 0.00,
    ('bonds', 'gold'): 0.05,
    ('bonds', 'cash'): 0.10,
    ('gold', 'cash'): 0.00
}

DEFAULT_FX = {
    'usd_cny': 7.10,
    'expected_drift': 0.015,
    'volatility': 0.05,
    'equity_fx_corr': -0.10
}

DEFAULT_WEIGHTS = {
    'cn_equity': 0.30,
    'global_equity': 0.20,
    'bonds': 0.35,
    'gold': 0.10,
    'cash': 0.05
}

PRESETS = {
    'conservative': {
        'name': '稳健',
        'description': '债券为主，控制波动',
        'weights': {'cn_equity': 0.15, 'global_equity': 0.10, 'bonds': 0.55, 'gold': 0.10, 'cash': 0.10}
    },
    'balanced': {
        'name': '均衡',
        'description': '股债均衡，含全球敞口',
        'weights': {'cn_equity': 0.30, 'global_equity': 0.20, 'bonds': 0.35, 'gold': 0.10, 'cash': 0.05}
    },
    'growth': {
        'name': '进取',
        'description': '权益为主，接受更大波动',
        'weights': {'cn_equity': 0.45, 'global_equity': 0.25, 'bonds': 0.15, 'gold': 0.10, 'cash': 0.05}
    },
    'global': {
        'name': '全球分散',
        'description': '提高海外权益与黄金比例',
        'weights': {'cn_equity': 0.20, 'global_equity': 0.45, 'bonds': 0.20, 'gold': 0.10, 'cash': 0.05}
    }
}


def correlation(key_a, key_b):
    if key_a == key_b:
        return 1.0
    return CORRELATIONS.get((key_a, key_b), CORRELATIONS.get((key_b, key_a), 0.0))


def normalize_fx(raw):
    fx = deepcopy(DEFAULT_FX)
    if isinstance(raw, dict):
        for key in fx:
            if raw.get(key) is not None:
                try:
                    fx[key] = float(raw[key])
                except (TypeError, ValueError):
                    pass
    fx['usd_cny'] = min(10.0, max(5.0, fx['usd_cny']))
    fx['expected_drift'] = min(0.05, max(-0.05, fx['expected_drift']))
    fx['volatility'] = min(0.15, max(0.0, fx['volatility']))
    fx['equity_fx_corr'] = min(0.5, max(-0.5, fx['equity_fx_corr']))
    return fx


def normalize_weights(raw):
    raw = raw if isinstance(raw, dict) else {}
    values = {}
    for key in ASSET_ORDER:
        try:
            values[key] = max(0.0, float(raw.get(key, 0) or 0))
        except (TypeError, ValueError):
            values[key] = 0.0
    total = sum(values.values())
    if total > 2:
        values = {key: value / 100.0 for key, value in values.items()}
        total = sum(values.values())
    if total <= 0:
        return deepcopy(DEFAULT_WEIGHTS)
    return {key: values[key] / total for key in ASSET_ORDER}


def _asset_cny_stats(asset, fx):
    if asset['currency'] == 'USD':
        local_return = asset['expected_return']
        local_vol = asset['volatility']
        fx_return = fx['expected_drift']
        fx_vol = fx['volatility']
        rho = fx['equity_fx_corr']
        expected = (1.0 + local_return) * (1.0 + fx_return) - 1.0
        volatility = sqrt(
            local_vol ** 2 + fx_vol ** 2 + 2.0 * rho * local_vol * fx_vol
        )
        return expected, volatility, local_return, local_vol
    return asset['expected_return'], asset['volatility'], asset['expected_return'], asset['volatility']


def analyze_portfolio(raw=None):
    raw = raw if isinstance(raw, dict) else {}
    weights = normalize_weights(raw.get('weights'))
    fx = normalize_fx(raw.get('fx'))
    source_preset = raw.get('preset') or 'custom'

    details = []
    expected_return = 0.0
    weighted_volatility = 0.0
    global_exposure = 0.0
    stats_by_key = {}

    for key in ASSET_ORDER:
        asset = ASSET_MAP[key]
        weight = weights[key]
        expected, volatility, local_return, local_vol = _asset_cny_stats(asset, fx)
        stats_by_key[key] = (expected, volatility)
        expected_return += weight * expected
        weighted_volatility += weight * volatility
        if asset['currency'] != BASE_CURRENCY:
            global_exposure += weight
        details.append({
            'key': key,
            'label': asset['label'],
            'short': asset['short'],
            'currency': asset['currency'],
            'color': asset['color'],
            'weight': weight,
            'weight_pct': round(weight * 100, 1),
            'expected_return': expected,
            'expected_return_pct': round(expected * 100, 2),
            'volatility': volatility,
            'volatility_pct': round(volatility * 100, 2),
            'local_return_pct': round(local_return * 100, 2),
            'local_volatility_pct': round(local_vol * 100, 2)
        })

    variance = 0.0
    for key_a in ASSET_ORDER:
        for key_b in ASSET_ORDER:
            var_a = stats_by_key[key_a][1]
            var_b = stats_by_key[key_b][1]
            rho = correlation(key_a, key_b)
            variance += weights[key_a] * weights[key_b] * rho * var_a * var_b
    volatility = sqrt(max(0.0, variance))
    diversification_ratio = (weighted_volatility / volatility) if volatility > 0 else 1.0

    return {
        'base_currency': BASE_CURRENCY,
        'preset': source_preset,
        'weights': weights,
        'weights_pct': {key: round(weights[key] * 100, 1) for key in ASSET_ORDER},
        'expected_return': expected_return,
        'expected_return_pct': round(expected_return * 100, 2),
        'volatility': volatility,
        'volatility_pct': round(volatility * 100, 2),
        'weighted_volatility_pct': round(weighted_volatility * 100, 2),
        'diversification_ratio': round(diversification_ratio, 2),
        'global_exposure': global_exposure,
        'global_exposure_pct': round(global_exposure * 100, 1),
        'assets': details,
        'fx': fx,
        'assumptions': '预期收益/波动为长期模型假设，不代表未来市场表现。'
    }


def options():
    return {
        'base_currency': BASE_CURRENCY,
        'assets': deepcopy(ASSETS),
        'presets': deepcopy(PRESETS),
        'default_weights': deepcopy(DEFAULT_WEIGHTS),
        'fx': deepcopy(DEFAULT_FX),
        'default_preset': 'balanced'
    }
