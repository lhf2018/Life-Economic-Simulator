# app.py - 个人经济模拟器完整版（修复版）
import json
import numpy as np
import random
import time
from flask import Flask, request, jsonify, send_file, Response, stream_with_context
from flask_cors import CORS
import os

from china_finance import estimate_wan, normalize_rules
from china_data import start_scheduler, refresh_async, get_status as get_data_status, get_stats, get_period
from global_portfolio import analyze_portfolio, options as portfolio_options

app = Flask(__name__)
app.secret_key = 'economic_simulator_secret_key_2024'
CORS(app)

# ==================== 决策因素定义 ====================

DECISION_CATEGORIES = {
    'career': {
        'name': '职业生涯',
        'factors': [
            {'id': 'job_change', 'name': '职业转换', 'icon': '💼'},
            {'id': 'promotion', 'name': '晋升/职级跃升', 'icon': '📈'},
            {'id': 'entrepreneurship', 'name': '创业启动', 'icon': '🚀'},
            {'id': 'side_business', 'name': '副业经营', 'icon': '💡'},
            {'id': 'career_gap', 'name': '职场空窗期', 'icon': '⏸️'},
            {'id': 'early_retirement', 'name': '提前退休', 'icon': '🏖️'},
            {'id': 'lifelong_learning', 'name': '终身学习', 'icon': '📚'}
        ]
    },
    'living': {
        'name': '居住与迁徙',
        'factors': [
            {'id': 'city_migration', 'name': '城市迁移', 'icon': '🌆'},
            {'id': 'buy_house', 'name': '购房', 'icon': '🏠'},
            {'id': 'change_house', 'name': '换房', 'icon': '🔄'},
            {'id': 'sell_house', 'name': '卖房变现', 'icon': '💰'},
            {'id': 'rent_change', 'name': '租房策略变更', 'icon': '🏢'},
            {'id': 'renovation', 'name': '装修/翻新', 'icon': '🔨'}
        ]
    },
    'family': {
        'name': '家庭与关系',
        'factors': [
            {'id': 'marriage', 'name': '结婚', 'icon': '💍'},
            {'id': 'divorce', 'name': '离婚', 'icon': '💔'},
            {'id': 'child_birth', 'name': '生育', 'icon': '👶'},
            {'id': 'child_education', 'name': '子女教育', 'icon': '🎓'},
            {'id': 'overseas_study', 'name': '子女留学', 'icon': '✈️'},
            {'id': 'parents_support', 'name': '父母赡养', 'icon': '👴'},
            {'id': 'family_illness', 'name': '家庭成员重疾', 'icon': '🏥'}
        ]
    },
    'health': {
        'name': '健康与风险',
        'factors': [
            {'id': 'major_illness', 'name': '重大疾病', 'icon': '⚠️'},
            {'id': 'long_term_care', 'name': '长期护理', 'icon': '🏥'},
            {'id': 'insurance', 'name': '商业保险配置', 'icon': '🛡️'},
            {'id': 'health_investment', 'name': '健康管理投入', 'icon': '💪'}
        ]
    },
    'lifestyle': {
        'name': '消费与生活方式',
        'factors': [
            {'id': 'buy_car', 'name': '购车', 'icon': '🚗'},
            {'id': 'car_replace', 'name': '换车周期', 'icon': '🔄'},
            {'id': 'travel', 'name': '年度旅行预算', 'icon': '✈️'},
            {'id': 'hobby', 'name': '兴趣爱好投入', 'icon': '🎨'},
            {'id': 'pet', 'name': '宠物', 'icon': '🐕'},
            {'id': 'luxury', 'name': '奢侈品消费', 'icon': '💎'}
        ]
    },
    'investment': {
        'name': '投资与财务',
        'factors': [
            {'id': 'asset_allocation', 'name': '资产配置调整', 'icon': '📊'},
            {'id': 'dca_plan', 'name': '定投计划', 'icon': '💰'},
            {'id': 'lump_sum', 'name': '一次性投资', 'icon': '💵'},
            {'id': 'early_repayment', 'name': '提前还贷', 'icon': '🏦'},
            {'id': 'refinance', 'name': '再融资', 'icon': '🔄'},
            {'id': 'tax_optimization', 'name': '税务优化', 'icon': '📋'},
            {'id': 'estate_planning', 'name': '遗产规划', 'icon': '📜'}
        ]
    },
    'education': {
        'name': '教育与传承',
        'factors': [
            {'id': 'child_education_fund', 'name': '子女教育金储备', 'icon': '🏫'},
            {'id': 'child_wedding', 'name': '子女婚嫁支持', 'icon': '💒'},
            {'id': 'child_house_down', 'name': '子女购房首付', 'icon': '🏡'},
            {'id': 'charity', 'name': '慈善捐赠', 'icon': '❤️'},
            {'id': 'family_trust', 'name': '家族信托', 'icon': '🏛️'}
        ]
    }
}


# ==================== 增强版蒙特卡洛模拟引擎 ====================

class EnhancedEconomicSimulator:
    """增强版经济模拟器 - 包含失业风险、收入波动、黑天鹅事件"""

    def __init__(self, user_profile, decisions, macro_params, risk_params, china_rules=None, portfolio=None):
        self.user = user_profile
        self.decisions = sorted(decisions, key=lambda x: x.get('age', 999))
        self.macro = macro_params
        self.risk = risk_params
        self.current_age = user_profile.get('current_age', 25)
        self.life_expectancy = user_profile.get('life_expectancy', 85)
        self.portfolio_summary = analyze_portfolio(portfolio) if portfolio else None
        if china_rules:
            self.china_rules = normalize_rules(china_rules)
            self.china_enabled = bool(self.china_rules.get('enabled'))
        else:
            self.china_rules = normalize_rules({'enabled': False})
            self.china_enabled = False
        self.retirement_age = int(self.china_rules.get('retirement_age', 60))
        self.china_summary = self._build_china_summary()

    def _build_china_summary(self):
        if not self.china_enabled:
            return {'enabled': False}
        gross = float(self.user.get('annual_income', 0) or 0)
        summary = estimate_wan(gross, self.china_rules)
        if self.current_age >= self.retirement_age:
            pension = gross * self.china_rules.get('pension_replacement_rate', 0.4)
            summary['pension_income'] = pension
            summary['gross_income'] = pension
            summary['net_income'] = pension
            summary['effective_rate'] = 0.0
        return summary

    def run_monte_carlo(self, iterations=2000):
        """运行蒙特卡洛模拟"""
        results = []
        unemployment_events = []
        black_swan_events = []

        for i in range(iterations):
            result, unemployment_count, black_swan_count = self._simulate_single_path()
            results.append(result)
            unemployment_events.append(unemployment_count)
            black_swan_events.append(black_swan_count)

            # 每500次打印进度
            if (i + 1) % 500 == 0:
                print(f"模拟进度: {i + 1}/{iterations}")

        percentiles = self._calculate_percentiles(results)
        percentiles['unemployment_probability'] = sum(1 for u in unemployment_events if u > 0) / iterations
        percentiles['avg_unemployment_months'] = np.mean(unemployment_events)
        percentiles['black_swan_probability'] = sum(1 for b in black_swan_events if b > 0) / iterations
        percentiles['china_summary'] = self.china_summary
        percentiles['portfolio_summary'] = self.portfolio_summary

        return percentiles

    def _check_unemployment(self, age, current_income, industry):
        """检查失业风险"""
        base_rate = self.risk.get('base_unemployment_rate', 0.035)

        # 年龄系数
        if age < 25:
            age_factor = 1.5
        elif age < 35:
            age_factor = 0.8
        elif age < 50:
            age_factor = 0.6
        elif age < 60:
            age_factor = 1.2
        else:
            age_factor = 2.0

        # 行业系数
        industry_risk = self.risk.get('industry_risk', {}).get(industry, 1.0)

        # 经济周期系数
        economic_cycle = np.random.normal(1.0, 0.2)

        unemployment_prob = base_rate * age_factor * industry_risk * economic_cycle
        unemployment_prob = min(0.4, unemployment_prob)

        if np.random.random() < unemployment_prob:
            duration = np.random.exponential(6)
            duration = min(24, int(duration))
            return True, duration, 0

        return False, 0, current_income

    def _check_income_decline(self, age, current_income):
        """检查收入下降风险"""
        decline_prob = self.risk.get('income_decline_probability', 0.05) * (1 + max(0, (age - 40) / 40))

        if np.random.random() < decline_prob:
            decline_rate = np.random.uniform(0.1, 0.5)
            new_income = current_income * (1 - decline_rate)
            return True, decline_rate, new_income

        return False, 0, current_income

    def _check_black_swan(self, age):
        """检查黑天鹅事件"""
        prob_per_year = self.risk.get('black_swan_probability', 0.008)

        if np.random.random() < prob_per_year:
            event_types = [
                {'name': '金融危机', 'market_drop': 0.4, 'duration': 3, 'income_drop': 0.2},
                {'name': '行业颠覆', 'market_drop': 0.3, 'duration': 2, 'income_drop': 0.3},
                {'name': '重大疫情', 'market_drop': 0.2, 'duration': 2, 'income_drop': 0.15},
                {'name': '政策巨变', 'market_drop': 0.25, 'duration': 1, 'income_drop': 0.1},
            ]
            event = random.choice(event_types)
            return True, event

        return False, None

    def _simulate_single_path(self):
        """单次模拟路径。开启中国规则后，收入按个税/五险一金/公积金折算，退休后领取养老金。"""
        age = self.current_age
        net_worth = float(self.user.get('net_worth', 0))
        annual_income = float(self.user.get('annual_income', 0))
        annual_expense = float(self.user.get('annual_expense', 0))

        if self.portfolio_summary:
            expected_return = self.portfolio_summary.get('expected_return', 0.05)
            volatility = self.portfolio_summary.get('volatility', 0.15)
        else:
            expected_return = self.macro.get('investment_return', 5.0) / 100
            volatility = self.macro.get('volatility', 0.15)
        inflation = self.macro.get('inflation', 2.5) / 100

        industry = self.user.get('industry', 'technology')
        use_china = self.china_enabled
        retirement_age = self.retirement_age
        pension_income = 0.0
        pension_started = False
        last_gross_salary = annual_income

        yearly_net_worth = []
        decision_index = 0
        unemployment_months_total = 0
        black_swan_count = 0
        unemployed_until_age = None

        while age <= self.life_expectancy:
            # 应用用户决策
            while decision_index < len(self.decisions) and self.decisions[decision_index].get('age', 999) <= age:
                decision = self.decisions[decision_index]
                net_worth, annual_income, annual_expense = self._apply_decision(
                    decision, net_worth, annual_income, annual_expense
                )
                decision_index += 1

            retired = use_china and age >= retirement_age
            housing_fund_inflow = 0.0

            if retired:
                if not pension_started:
                    base_salary = last_gross_salary if last_gross_salary > 0 else annual_income
                    pension_income = base_salary * self.china_rules.get('pension_replacement_rate', 0.4)
                    pension_started = True
                actual_annual_income = pension_income
                annual_expense_this_year = annual_expense * self.china_rules.get('retirement_expense_ratio', 0.75)
            else:
                if annual_income > 0:
                    last_gross_salary = annual_income

                # 处理失业状态
                if unemployed_until_age and age < unemployed_until_age:
                    unemployment_benefit = annual_income * 0.3 / 12
                    actual_annual_income = unemployment_benefit * 12
                else:
                    unemployed_until_age = None
                    actual_annual_income = annual_income

                    is_unemployed, duration, new_income = self._check_unemployment(age, annual_income, industry)
                    if is_unemployed:
                        unemployed_until_age = age + duration / 12
                        unemployment_months_total += duration
                        actual_annual_income = new_income
                    else:
                        has_decline, decline_rate, new_income = self._check_income_decline(age, annual_income)
                        if has_decline:
                            annual_income = new_income
                        if use_china:
                            take_home = estimate_wan(annual_income, self.china_rules)
                            actual_annual_income = take_home.get('net_income', annual_income)
                            housing_fund_inflow = (
                                take_home.get('employee_housing', 0) +
                                take_home.get('employer_housing', 0)
                            )
                        else:
                            actual_annual_income = annual_income

                # 失业期间领取失业保险金，不缴社保/公积金，也没有公积金入账
                if use_china and unemployed_until_age and age < unemployed_until_age:
                    actual_annual_income = annual_income * 0.3
                    housing_fund_inflow = 0.0

                annual_expense_this_year = annual_expense

            # 检查黑天鹅事件
            has_black_swan, event = self._check_black_swan(age)
            black_swan_multiplier = 1.0
            if has_black_swan:
                black_swan_count += 1
                black_swan_multiplier = 1 - event['market_drop']
                if not retired:
                    actual_annual_income *= (1 - event['income_drop'])

            # 投资收益（带随机波动）
            investment_return = np.random.normal(expected_return, volatility)
            investment_return = max(-0.3, min(0.3, investment_return))
            investment_return *= black_swan_multiplier

            # 计算投资收益（基于当前净资产）
            investment_gain = net_worth * investment_return
            net_worth += investment_gain

            # 加上税后收入、公积金入账，减去年支出
            net_worth += actual_annual_income
            net_worth += housing_fund_inflow
            net_worth -= annual_expense_this_year

            # 确保净资产不会负得离谱（但允许负债）
            net_worth = max(-500, min(10000000, net_worth))

            # 记录每年的净资产
            yearly_net_worth.append(net_worth)

            # 年龄增长
            age += 1

            # 收入/养老金和支出随通胀增长
            if retired:
                pension_income *= (1 + inflation)
            elif not unemployed_until_age or age >= unemployed_until_age:
                annual_income *= (1 + inflation)
            annual_expense *= (1 + inflation)

            # 防止数值过大
            if net_worth > 10000000:
                net_worth = 10000000

        return yearly_net_worth, unemployment_months_total, black_swan_count

    def _apply_decision(self, decision, net_worth, income, expense):
        """应用单个决策"""
        one_time = decision.get('one_time_cashflow')
        if one_time is not None:
            net_worth += float(one_time)

        income_change = decision.get('income_change')
        if income_change:
            if income_change.get('type') == 'percent':
                income *= (1 + income_change.get('value', 0) / 100)
            elif income_change.get('type') == 'absolute':
                income += income_change.get('value', 0)

        expense_change = decision.get('expense_change')
        if expense_change:
            if expense_change.get('type') == 'percent':
                expense *= (1 + expense_change.get('value', 0) / 100)
            elif expense_change.get('type') == 'absolute':
                expense += expense_change.get('value', 0)

        if decision.get('type') == 'buy_house':
            mortgage = decision.get('mortgage')
            if mortgage:
                expense += mortgage * 12

        if decision.get('type') == 'child_birth':
            monthly_increase = decision.get('monthly_expense_increase')
            if monthly_increase:
                expense += monthly_increase * 12

        return net_worth, income, expense

    def _calculate_percentiles(self, results):
        """计算分位数 - 修复最终净资产计算"""
        if not results:
            return {}

        # 获取最大长度
        max_len = max(len(r) for r in results)

        # 补齐所有序列到相同长度
        padded_results = []
        for r in results:
            if len(r) < max_len:
                # 用最后一个值填充
                padded = r + [r[-1]] * (max_len - len(r))
            else:
                padded = r[:max_len]
            padded_results.append(padded)

        results_array = np.array(padded_results)

        # 计算各分位数
        p10 = np.percentile(results_array, 10, axis=0).tolist()
        p25 = np.percentile(results_array, 25, axis=0).tolist()
        p50 = np.percentile(results_array, 50, axis=0).tolist()
        p75 = np.percentile(results_array, 75, axis=0).tolist()
        p90 = np.percentile(results_array, 90, axis=0).tolist()

        # 生成年龄列表
        ages = list(range(self.current_age, self.current_age + max_len))

        percentiles = {
            'p10': p10,
            'p25': p25,
            'p50': p50,
            'p75': p75,
            'p90': p90,
            'ages': ages
        }

        # 计算60岁时的净资产
        # 找到60岁在年龄列表中的索引
        target_age = 60
        if target_age in ages:
            idx = ages.index(target_age)
            percentiles['final_net_worth'] = p50[idx] if idx < len(p50) else p50[-1]
            percentiles['final_net_worth_p10'] = p10[idx] if idx < len(p10) else p10[-1]
            percentiles['final_net_worth_p90'] = p90[idx] if idx < len(p90) else p90[-1]
        else:
            # 如果60岁不在范围内，使用最后一个值
            percentiles['final_net_worth'] = p50[-1] if p50 else 0
            percentiles['final_net_worth_p10'] = p10[-1] if p10 else 0
            percentiles['final_net_worth_p90'] = p90[-1] if p90 else 0

        # 计算财务自由年龄（4%法则）
        annual_expense = self.user.get('annual_expense', 0)
        if annual_expense > 0:
            fi_age = None
            fi_age_p10 = None
            fi_target = annual_expense * 25  # 4%法则需要的资产

            # 基于中位数计算
            for i, nw in enumerate(p50):
                if nw >= fi_target:
                    fi_age = ages[i] if i < len(ages) else None
                    break

            # 基于保守情景（10%分位）计算
            for i, nw in enumerate(p10):
                if nw >= fi_target:
                    fi_age_p10 = ages[i] if i < len(ages) else None
                    break

            percentiles['fi_age'] = fi_age if fi_age else '无法达到'
            percentiles['fi_age_p10'] = fi_age_p10 if fi_age_p10 else '无法达到'

        return percentiles


# ==================== AI分析功能 ====================

def ai_analyze_results(simulation_results, user_config, risk_params):
    """分析模拟结果"""
    if not simulation_results:
        return "请先运行模拟获取结果。"

    final_nw = simulation_results.get('final_net_worth', 0)
    final_nw_p10 = simulation_results.get('final_net_worth_p10', 0)
    final_nw_p90 = simulation_results.get('final_net_worth_p90', 0)
    fi_age = simulation_results.get('fi_age', '无法达到')
    fi_age_p10 = simulation_results.get('fi_age_p10', '无法达到')
    unemployment_prob = simulation_results.get('unemployment_probability', 0) * 100
    avg_unemployment = simulation_results.get('avg_unemployment_months', 0)
    black_swan_prob = simulation_results.get('black_swan_probability', 0) * 100

    analysis = f"""根据您的财务规划，考虑失业风险、收入波动和黑天鹅事件后：

📊 核心发现：
• 60岁时净资产中位数：{final_nw:.0f} 万元
• 乐观情景（90%分位）：{final_nw_p90:.0f} 万元
• 保守情景（10%分位）：{final_nw_p10:.0f} 万元
• 预计实现财务自由年龄：{fi_age} 岁（保守估计：{fi_age_p10} 岁）

⚠️ 风险评估：
• 职业生涯中失业概率：{unemployment_prob:.1f}%
• 平均失业时长：{avg_unemployment:.1f} 个月
• 黑天鹅事件概率：{black_swan_prob:.1f}%

💡 基于风险的建议：
"""

    if unemployment_prob > 30:
        analysis += "• 🔴 失业风险较高，建议：\n  - 建立12-24个月的应急储备金\n  - 考虑发展副业或被动收入来源\n  - 持续学习提升核心竞争力\n"
    elif unemployment_prob > 15:
        analysis += "• 🟡 存在中等失业风险，建议：\n  - 建立6-12个月应急储备金\n  - 关注行业发展趋势\n"
    else:
        analysis += "• 🟢 失业风险可控，保持当前职业发展策略\n"

    if final_nw_p10 < final_nw * 0.5:
        analysis += "• ⚠️ 极端情况下资产缩水严重，建议：\n  - 增加防御性资产配置\n  - 考虑购买失业保险或收入保障保险\n"

    if black_swan_prob > 10:
        analysis += "• 🌊 黑天鹅事件概率较高，建议：\n  - 保持资产多元化\n  - 预留现金储备应对危机\n"

    analysis += "\n📈 优化建议：\n• 考虑增加投资组合的防御性\n• 定期复盘和调整决策因素\n• 关注行业变化，提前规划职业转型\n\n⚠️ 注意：本模拟已包含失业、降薪、黑天鹅等风险因素，仅供参考。"

    return analysis


def ai_parse_user_input(user_input, current_config=None):
    """解析用户输入"""
    import re

    result = {
        'user_profile': {},
        'decisions': [],
        'risk_preference': {}
    }

    age_match = re.search(r'(\d+)\s*岁', user_input)
    if age_match:
        result['user_profile']['current_age'] = int(age_match.group(1))

    income_match = re.search(r'收入[：:]\s*(\d+)', user_input)
    if not income_match:
        income_match = re.search(r'年薪(\d+)', user_input)
    if income_match:
        result['user_profile']['annual_income'] = float(income_match.group(1))

    expense_match = re.search(r'支出[：:]\s*(\d+)', user_input)
    if expense_match:
        result['user_profile']['annual_expense'] = float(expense_match.group(1))

    industries = {'互联网': 'technology', '金融': 'finance', '制造业': 'manufacturing',
                  '教育': 'education', '医疗': 'healthcare', '房地产': 'real_estate'}
    for cn, en in industries.items():
        if cn in user_input:
            result['user_profile']['industry'] = en
            break

    if '保守' in user_input:
        result['risk_preference'] = {'base_unemployment_rate': 0.02, 'income_decline_probability': 0.03}
    elif '激进' in user_input:
        result['risk_preference'] = {'base_unemployment_rate': 0.05, 'income_decline_probability': 0.08}
    else:
        result['risk_preference'] = {'base_unemployment_rate': 0.035, 'income_decline_probability': 0.05}

    age = int(age_match.group(1)) if age_match else 30

    if '买房' in user_input:
        result['decisions'].append({
            'type': 'buy_house',
            'name': '购房',
            'age': age,
            'one_time_cashflow': -150,
            'expense_change': {'type': 'absolute', 'value': 21.6},
            'description': '购房决策'
        })

    if '结婚' in user_input:
        result['decisions'].append({
            'type': 'marriage',
            'name': '结婚',
            'age': age,
            'one_time_cashflow': -15,
            'description': '结婚决策'
        })

    if '孩子' in user_input or '生育' in user_input:
        result['decisions'].append({
            'type': 'child_birth',
            'name': '生育',
            'age': age,
            'monthly_expense_increase': 0.35,
            'expense_change': {'type': 'absolute', 'value': 4.2},
            'description': '生育决策'
        })

    if '读研' in user_input or '考研' in user_input:
        result['decisions'].append({
            'type': 'lifelong_learning',
            'name': '读研',
            'age': 26,
            'one_time_cashflow': -15,
            'income_change': {'type': 'percent', 'value': 30},
            'description': '读研深造'
        })

    if '跳槽' in user_input or '换工作' in user_input:
        result['decisions'].append({
            'type': 'job_change',
            'name': '职业转换',
            'age': age,
            'income_change': {'type': 'percent', 'value': 40},
            'description': '职业转换'
        })

    if not result['user_profile'] and not result['decisions']:
        return None

    return result


# ==================== 中国官方基准 ====================

def build_china_baseline():
    """当前中国官方人均口径基准，用于一键设置。"""
    stats = get_stats()
    period = get_period()
    income = round(float(stats.get('urban_income', 56502)) / 10000, 2)
    expense = round(float(stats.get('urban_consumption', 35869)) / 10000, 2)
    net_worth = round(float(stats.get('deposits_per_capita', 118900)) / 10000, 2)
    life_expectancy = float(stats.get('life_expectancy', 79.25))
    base_unemployment = float(stats.get('urban_unemployment', 0.052))

    return {
        'period': period,
        'profile': {
            'annual_income': income,
            'annual_expense': expense,
            'net_worth': net_worth,
            'life_expectancy': life_expectancy,
            'industry': 'national'
        },
        'risk': {
            'base_unemployment_rate': base_unemployment,
            'income_decline_probability': 0.05,
            'black_swan_probability': 0.008
        },
        'china_rules': {
            'enabled': False,
            'city_tier': 'tier1',
            'housing_fund_rate': 0.12,
            'special_deduction': 0,
            'retirement_age': 60
        },
        'official_fields': [
            'annual_income', 'annual_expense', 'net_worth',
            'life_expectancy', 'base_unemployment_rate'
        ],
        'assumption_fields': ['income_decline_probability', 'black_swan_probability'],
        'note': '收入/支出采用城镇居民人均可支配收入与人均消费支出，属于税后口径，因此默认关闭个税/五险一金，避免重复扣减；净资产用住户人均存款近似，不含房产与负债；基础失业率采用 2025 年全国城镇调查失业率 5.2%，模型仍按年龄/行业系数调整；收入下降/黑天鹅为模型假设；年龄保留当前值。'
    }


# ==================== Flask 路由 ====================

@app.before_request
def ensure_data_scheduler():
    start_scheduler()


@app.route('/')
def index():
    """返回HTML页面"""
    return send_file('templates/index.html')


@app.route('/api/categories')
def get_categories():
    """获取决策因素分类"""
    return jsonify(DECISION_CATEGORIES)


@app.route('/api/china-baseline')
def get_china_baseline():
    """当前中国官方人均数据的一键设置基准"""
    return jsonify(build_china_baseline())


@app.route('/api/data/status')
def data_status():
    """官方数据抓取状态"""
    return jsonify(get_data_status())


@app.route('/api/data/refresh', methods=['POST'])
def data_refresh():
    """异步触发官方数据刷新"""
    started = refresh_async()
    return jsonify({
        'success': True,
        'started': started,
        'status': get_data_status()
    })


@app.route('/api/portfolio/options')
def get_portfolio_options():
    """全球资产配置的资产、预设与汇率假设"""
    return jsonify(portfolio_options())


@app.route('/api/portfolio/analyze', methods=['POST'])
def analyze_portfolio_api():
    """分析一组全球资产配置"""
    try:
        data = request.json or {}
        raw = data.get('portfolio', data)
        return jsonify({'success': True, 'summary': analyze_portfolio(raw)})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/simulate', methods=['POST'])
def simulate():
    """运行模拟"""
    try:
        data = request.json

        user_profile = data.get('user_profile', {})
        decisions = data.get('decisions', [])
        macro_params = data.get('macro_params', {
            'inflation': 2.5,
            'investment_return': 5.0,
            'volatility': 0.15
        })

        default_risk_params = {
            'base_unemployment_rate': 0.035,
            'income_decline_probability': 0.05,
            'black_swan_probability': 0.008,
            'industry_risk': {
                'technology': 1.2,
                'finance': 0.8,
                'manufacturing': 1.0,
                'education': 0.9,
                'healthcare': 0.7,
                'real_estate': 1.1,
                'national': 1.0
            }
        }
        risk_params = data.get('risk_params') or {}
        for key, value in default_risk_params.items():
            risk_params.setdefault(key, value)
        risk_params['industry_risk'] = {
            **default_risk_params['industry_risk'],
            **(risk_params.get('industry_risk') or {})
        }
        china_rules = data.get('china_rules')
        portfolio = data.get('portfolio')

        simulator = EnhancedEconomicSimulator(
            user_profile, decisions, macro_params, risk_params, china_rules, portfolio
        )
        results = simulator.run_monte_carlo(iterations=2000)

        ai_insights = ai_analyze_results(results, user_profile, risk_params)

        return jsonify({
            'success': True,
            'results': results,
            'ai_insights': ai_insights
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({
            'success': False,
            'error': str(e)
        })


@app.route('/api/ai-parse', methods=['POST'])
def ai_parse():
    """AI解析用户输入"""
    data = request.json
    user_input = data.get('input', '')
    current_config = data.get('current_config', None)

    parsed = ai_parse_user_input(user_input, current_config)

    return jsonify({
        'success': parsed is not None,
        'data': parsed
    })


@app.route('/api/stream-analysis', methods=['POST'])
def stream_analysis():
    """流式输出详细分析"""
    data = request.json

    user_profile = data.get('user_profile', {})
    decisions = data.get('decisions', [])
    results = data.get('simulation_results', {})
    risk_params = data.get('risk_params', {})

    def generate():
        final_nw = results.get('final_net_worth', 0)
        fi_age = results.get('fi_age', '无法达到')
        fi_age_p10 = results.get('fi_age_p10', '无法达到')
        unemployment_prob = results.get('unemployment_probability', 0) * 100
        avg_unemployment = results.get('avg_unemployment_months', 0)
        black_swan_prob = results.get('black_swan_probability', 0) * 100

        # 使用字符串拼接而不是f-string中的反斜杠
        yield 'data: ' + json.dumps({'content': '# 📊 财务模拟结果深度分析\n\n'}) + '\n\n'
        time.sleep(0.05)

        yield 'data: ' + json.dumps({'content': '## 一、核心指标解读\n\n'}) + '\n\n'
        time.sleep(0.05)

        content = '根据您的财务规划，我们运行了 **2000次蒙特卡洛模拟**，综合考虑了失业风险、收入波动和黑天鹅事件。\n\n'
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.05)

        yield 'data: ' + json.dumps({'content': '### 📈 净资产预测\n'}) + '\n\n'
        time.sleep(0.03)

        content = '- **中位数预测**：到60岁时，您的净资产约为 **{}万元**\n'.format(final_nw)
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.03)

        content = '- **乐观情景（90%分位）**：{}万元\n'.format(results.get('final_net_worth_p90', 0))
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.03)

        content = '- **保守情景（10%分位）**：{}万元\n\n'.format(results.get('final_net_worth_p10', 0))
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.05)

        yield 'data: ' + json.dumps({'content': '### 🎯 财务自由分析\n'}) + '\n\n'
        time.sleep(0.03)

        content = '- **预计实现财务自由年龄**：{}岁\n'.format(fi_age)
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.03)

        content = '- **保守估计**：{}岁（考虑最坏情况）\n\n'.format(fi_age_p10)
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.05)

        yield 'data: ' + json.dumps({'content': '## 二、风险评估与不确定性\n\n'}) + '\n\n'
        time.sleep(0.05)

        yield 'data: ' + json.dumps({'content': '### ⚠️ 失业风险\n'}) + '\n\n'
        time.sleep(0.03)

        content = '- **职业生涯中至少经历一次失业的概率**：{:.1f}%\n'.format(unemployment_prob)
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.03)

        content = '- **平均失业时长**：{:.1f}个月\n'.format(avg_unemployment)
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.03)

        if unemployment_prob > 30:
            content = '> 您的失业风险较高，这与您所在的{}行业特性和年龄阶段有关。建议建立12-24个月的应急储备金。\n\n'.format(
                user_profile.get('industry', '未知'))
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        elif unemployment_prob > 15:
            content = '> 您的失业风险处于中等水平，建议建立6-12个月的应急储备金，并持续提升核心竞争力。\n\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        else:
            content = '> 您的失业风险可控，保持当前的职业发展策略即可。\n\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.05)

        yield 'data: ' + json.dumps({'content': '### 🌊 黑天鹅事件风险\n'}) + '\n\n'
        time.sleep(0.03)

        content = '- **一生中经历至少一次黑天鹅事件的概率**：{:.1f}%\n\n'.format(black_swan_prob)
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.03)

        if black_swan_prob > 10:
            content = '> 黑天鹅事件概率较高，建议保持资产多元化，预留现金储备应对危机。\n\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.05)

        annual_income = user_profile.get('annual_income', 0)
        annual_expense = user_profile.get('annual_expense', 0)
        savings_rate = (annual_income - annual_expense) / annual_income * 100 if annual_income > 0 else 0

        yield 'data: ' + json.dumps({'content': '## 三、收支结构分析\n\n'}) + '\n\n'
        time.sleep(0.05)

        content = '- **年收入**：{}万\n'.format(annual_income)
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.03)

        content = '- **年支出**：{}万\n'.format(annual_expense)
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.03)

        content = '- **储蓄率**：{:.1f}%\n\n'.format(savings_rate)
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.03)

        if savings_rate < 20:
            content = '> 您的储蓄率偏低，建议将储蓄率提升至30%以上，这将显著改善财务自由时间。\n\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        elif savings_rate < 40:
            content = '> 您的储蓄率处于中等水平，保持当前储蓄习惯，适当增加投资比例。\n\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        else:
            content = '> 您的储蓄率良好，继续保持！\n\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.05)

        yield 'data: ' + json.dumps({'content': '## 四、总结与建议\n\n'}) + '\n\n'
        time.sleep(0.05)

        yield 'data: ' + json.dumps({'content': '### ✅ 做得好的地方\n'}) + '\n\n'
        time.sleep(0.03)

        if savings_rate > 30:
            content = '- 储蓄率较高，为财富积累打下良好基础\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        if decisions:
            content = '- 有明确的人生规划，主动管理财务\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        if final_nw > 500:
            content = '- 长期财富积累前景乐观\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.05)

        yield 'data: ' + json.dumps({'content': '### ⚠️ 需要关注的风险点\n'}) + '\n\n'
        time.sleep(0.03)

        if unemployment_prob > 20:
            content = '- 失业风险较高，需加强职业竞争力和应急储备\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        if savings_rate < 30:
            content = '- 储蓄率偏低，影响财富积累速度\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        if final_nw < 300:
            content = '- 长期财富积累不足，可能需要延迟退休或降低退休生活标准\n'
            yield 'data: ' + json.dumps({'content': content}) + '\n\n'
        time.sleep(0.05)

        content = '\n> 本报告基于蒙特卡洛模拟生成，考虑了真实世界的不确定性。建议每半年复盘一次，根据实际情况调整规划。\n'
        yield 'data: ' + json.dumps({'content': content}) + '\n\n'

        yield 'data: [DONE]\n\n'

    return Response(stream_with_context(generate()),
                    mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache',
                             'X-Accel-Buffering': 'no'})


@app.route('/api/optimization-suggestions', methods=['POST'])
def optimization_suggestions():
    """生成优化建议"""
    data = request.json

    user_profile = data.get('user_profile', {})
    decisions = data.get('decisions', [])
    results = data.get('simulation_results', {})
    risk_params = data.get('risk_params', {})

    suggestions = []

    final_nw = results.get('final_net_worth', 0)
    savings_rate = (user_profile.get('annual_income', 0) - user_profile.get('annual_expense', 0)) / max(1,
                                                                                                        user_profile.get(
                                                                                                            'annual_income',
                                                                                                            1)) * 100
    unemployment_prob = results.get('unemployment_probability', 0) * 100

    if savings_rate < 20:
        suggestions.append({
            'content': '提高储蓄率至30%以上',
            'effect': '预计60岁净资产增加50-80万',
            'difficulty': '中等'
        })
    elif savings_rate < 35:
        suggestions.append({
            'content': '优化支出结构，减少非必要消费',
            'effect': '每年多储蓄3-5万',
            'difficulty': '简单'
        })

    suggestions.append({
        'content': '每月定投指数基金3000元',
        'effect': '长期年化收益预计提升2-3%',
        'difficulty': '简单'
    })

    if unemployment_prob > 25:
        suggestions.append({
            'content': '建立12-24个月的应急储备金',
            'effect': '降低失业期间的财务压力',
            'difficulty': '中等'
        })
    elif unemployment_prob > 15:
        suggestions.append({
            'content': '建立6-12个月的应急储备金',
            'effect': '应对短期失业风险',
            'difficulty': '简单'
        })

    industry = user_profile.get('industry', 'technology')
    if industry == 'technology':
        suggestions.append({
            'content': '考虑向AI/数据科学领域转型',
            'effect': '收入预期提升30-50%，降低失业风险',
            'difficulty': '复杂'
        })
    elif industry == 'manufacturing':
        suggestions.append({
            'content': '学习自动化/数字化技能',
            'effect': '增强职业竞争力',
            'difficulty': '中等'
        })

    suggestions.append({
        'content': '优化资产配置，增加权益类投资比例至50-60%',
        'effect': '长期收益提升，但波动加大',
        'difficulty': '中等'
    })

    has_house = any(d.get('type') == 'buy_house' for d in decisions)
    if not has_house:
        suggestions.append({
            'content': '考虑购房规划',
            'effect': '强制储蓄，享受资产增值',
            'difficulty': '复杂'
        })

    suggestions.append({
        'content': '配置重疾险和医疗险',
        'effect': '防范重大疾病导致的财务危机',
        'difficulty': '简单'
    })

    return jsonify({
        'success': True,
        'suggestions': suggestions[:6]
    })


@app.route('/api/export-config', methods=['POST'])
def export_config():
    """导出配置为JSON"""
    data = request.json
    config = data.get('config', {})

    config_str = json.dumps(config, ensure_ascii=False)

    return jsonify({
        'success': True,
        'config': config,
        'config_json': config_str
    })


@app.route('/api/import-config', methods=['POST'])
def import_config():
    """导入配置"""
    data = request.json
    config_json = data.get('config_json', '')

    try:
        config = json.loads(config_json)
        return jsonify({
            'success': True,
            'config': config
        })
    except:
        return jsonify({
            'success': False,
            'error': '无效的配置格式'
        })


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)