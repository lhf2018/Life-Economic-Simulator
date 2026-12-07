"""中国大陆个人财务规则：个税、五险一金、公积金与养老金估算。

所有金额输入输出使用「万元」，内部计算使用元。
规则为简化估算，不考虑年终奖单独计税、专项附加扣除细节、地区差异和单位缴费的完整社保待遇。
"""
from copy import deepcopy

CITY_TIERS = {
    'tier1': {'label': '一线城市', 'avg_wage': 180000},
    'new_tier1': {'label': '新一线城市', 'avg_wage': 120000},
    'tier2': {'label': '二线城市', 'avg_wage': 90000},
    'tier3': {'label': '三四线城市', 'avg_wage': 70000}
}

SOCIAL_RATES = {
    'pension': 0.08,
    'medical': 0.02,
    'unemployment': 0.005
}

IIT_BRACKETS = [
    (36000, 0.03, 0),
    (144000, 0.10, 2520),
    (300000, 0.20, 16920),
    (420000, 0.25, 31920),
    (660000, 0.30, 52920),
    (960000, 0.35, 85920),
    (float('inf'), 0.45, 181920)
]

DEFAULT_RULES = {
    'enabled': True,
    'city_tier': 'tier1',
    'housing_fund_rate': 0.12,
    'special_deduction': 0,
    'retirement_age': 60,
    'pension_replacement_rate': 0.4,
    'retirement_expense_ratio': 0.75
}


def normalize_rules(rules=None):
    merged = deepcopy(DEFAULT_RULES)
    if isinstance(rules, dict):
        merged.update({key: value for key, value in rules.items() if value is not None})
    merged['enabled'] = bool(merged.get('enabled', True))
    if merged.get('city_tier') not in CITY_TIERS:
        merged['city_tier'] = DEFAULT_RULES['city_tier']
    merged['housing_fund_rate'] = min(0.12, max(0.05, float(merged.get('housing_fund_rate', 0.12))))
    merged['special_deduction'] = min(60000, max(0, float(merged.get('special_deduction', 0))))
    merged['retirement_age'] = min(70, max(50, int(merged.get('retirement_age', 60))))
    merged['pension_replacement_rate'] = min(0.8, max(0.2, float(merged.get('pension_replacement_rate', 0.4))))
    merged['retirement_expense_ratio'] = min(1.0, max(0.4, float(merged.get('retirement_expense_ratio', 0.75))))
    return merged


def contribution_base(gross_yuan, city_tier):
    tier = CITY_TIERS.get(city_tier, CITY_TIERS['tier1'])
    floor = tier['avg_wage'] * 0.6
    cap = tier['avg_wage'] * 3.0
    return min(cap, max(floor, float(gross_yuan)))


def calc_contributions(gross_yuan, city_tier, housing_fund_rate):
    base = contribution_base(gross_yuan, city_tier)
    pension = base * SOCIAL_RATES['pension']
    medical = base * SOCIAL_RATES['medical']
    unemployment = base * SOCIAL_RATES['unemployment']
    housing = base * housing_fund_rate
    return {
        'base': base,
        'pension': pension,
        'medical': medical,
        'unemployment': unemployment,
        'housing_employee': housing,
        'housing_employer': housing,
        'employee_social': pension + medical + unemployment,
        'employee_total': pension + medical + unemployment + housing
    }


def calc_iit(taxable_yuan):
    taxable = max(0.0, float(taxable_yuan))
    if taxable <= 0:
        return 0.0
    for upper, rate, quick_deduction in IIT_BRACKETS:
        if taxable <= upper:
            return max(0.0, taxable * rate - quick_deduction)
    return 0.0


def estimate(gross_yuan, rules=None):
    rules = normalize_rules(rules)
    gross = max(0.0, float(gross_yuan or 0))
    if gross <= 0:
        return {
            'enabled': rules['enabled'],
            'gross_income': 0.0,
            'net_income': 0.0,
            'employee_social': 0.0,
            'employee_housing': 0.0,
            'employer_housing': 0.0,
            'iit': 0.0,
            'taxable_income': 0.0,
            'effective_rate': 0.0,
            'city_tier': rules['city_tier'],
            'retirement_age': rules['retirement_age']
        }

    contributions = calc_contributions(gross, rules['city_tier'], rules['housing_fund_rate'])
    taxable = max(0.0, gross - 60000 - contributions['employee_total'] - rules['special_deduction'])
    iit = calc_iit(taxable)
    net = max(0.0, gross - contributions['employee_total'] - iit)
    return {
        'enabled': rules['enabled'],
        'gross_income': gross,
        'net_income': net,
        'employee_social': contributions['employee_social'],
        'employee_housing': contributions['housing_employee'],
        'employer_housing': contributions['housing_employer'],
        'iit': iit,
        'taxable_income': taxable,
        'effective_rate': (gross - net) / gross if gross else 0.0,
        'city_tier': rules['city_tier'],
        'retirement_age': rules['retirement_age']
    }


def estimate_wan(gross_wan, rules=None):
    rules = normalize_rules(rules)
    if not rules['enabled']:
        return {'enabled': False}
    result = estimate(float(gross_wan or 0) * 10000, rules)
    money_keys = ['net_income', 'employee_social', 'employee_housing', 'employer_housing', 'iit', 'taxable_income']
    for key in money_keys:
        result[key] = result[key] / 10000
    result['gross_income'] = float(gross_wan or 0)
    result['city_tier'] = rules['city_tier']
    result['city_label'] = CITY_TIERS[rules['city_tier']]['label']
    result['retirement_age'] = rules['retirement_age']
    result['pension_replacement_rate'] = rules['pension_replacement_rate']
    result['retirement_expense_ratio'] = rules['retirement_expense_ratio']
    return result
