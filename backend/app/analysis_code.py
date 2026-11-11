"""Reviewed preset scripts. All execution takes place in E2B, never via local exec."""

PRESET_CODE = '''import json, math, random, statistics
from datetime import date, timedelta

data = json.load(open('/home/user/data.json'))
config = data['input']
symbols, prices = data['symbols'], data['prices']
n = len(symbols)
returns = {s: [prices[i][s] / prices[i-1][s] - 1 for i in range(1, len(prices))] for s in symbols}
portfolio = [sum(returns[s][i] for s in symbols)/n for i in range(len(prices)-1)]
investment, horizon = config['investment'], config['horizon']

def quantile(values, p):
    v = sorted(values)
    position = (len(v)-1)*p
    lo = int(position)
    return v[lo] + (v[min(lo+1, len(v)-1)]-v[lo])*(position-lo)

def drawdown(values):
    peak, worst = values[0], 0
    for value in values:
        peak = max(peak, value)
        worst = min(worst, value/peak-1)
    return worst*100

def curve(rs):
    values = [investment]
    for r in rs:
        values.append(values[-1]*(1+r))
    return values

def future_dates():
    current = date.fromisoformat(prices[-1]['date'])
    dates = [current.isoformat()]
    while len(dates) <= horizon:
        current += timedelta(days=1)
        if current.weekday() < 5:
            dates.append(current.isoformat())
    return dates

def point(day, value):
    return {'date': day, 'value': round(value, 6)}

assumptions = [
    'IEX observed daily closes, split adjusted; dividends, fees, taxes and slippage excluded.',
    'Only dates observed for every symbol are used. Missing dates are not filled.',
    'Portfolio weights are equal and rebalanced daily; fractional shares are assumed.',
    '252 observations per year for annualization. Historical estimates are not investment advice.'
]
warnings = ['IEX prices and volume represent one venue, not the consolidated Nasdaq market.']
series, rows, metrics = [], [], []
kind = config['kind']
if kind == 'projection':
    random.seed(42)
    paths = [curve(random.choices(portfolio, k=horizon)) for _ in range(500)]
    dates = future_dates()
    for p, label in [(0.1, '10th percentile'), (0.5, 'Median'), (0.9, '90th percentile')]:
        series.append({'label': label, 'points': [point(d, quantile([path[i] for path in paths], p)) for i, d in enumerate(dates)]})
    endings = [p[-1] for p in paths]
    metrics = [{'label': 'Median ending value', 'value': quantile(endings, .5), 'unit': 'USD'},
               {'label': '10th percentile ending value', 'value': quantile(endings, .1), 'unit': 'USD'},
               {'label': '90th percentile ending value', 'value': quantile(endings, .9), 'unit': 'USD'},
               {'label': 'Simulated loss frequency', 'value': sum(v < investment for v in endings)/5, 'unit': '%'}]
    rows = [{'percentile': p, 'ending_value_usd': round(quantile(endings, p/100), 2)} for p in [5, 10, 25, 50, 75, 90, 95]]
    assumptions += ['500 independent bootstrap paths of observed portfolio daily returns, seed 42; no fitted price forecast.',
                    'Future chart dates skip weekends only; exchange holidays are not modeled.']
    warnings += ['Percentiles describe this resampling experiment, not a calibrated forecast or guaranteed confidence interval.',
                 'Independent resampling ignores serial correlation and regime shifts; one year of IEX history may understate risk.']
    summary = 'Historical bootstrap experiment over %d future observations.' % horizon
elif kind == 'risk':
    values = curve(portfolio)
    series = [{'label': 'Equal-weight portfolio', 'points': [point(p['date'], v) for p,v in zip(prices,values)]}]
    metrics = [{'label': 'Observed portfolio price return', 'value': (values[-1]/investment-1)*100, 'unit': '%'},
               {'label': 'Annualized daily volatility', 'value': statistics.stdev(portfolio)*math.sqrt(252)*100, 'unit': '%'},
               {'label': 'Historical daily 5% return quantile', 'value': quantile(portfolio,.05)*100, 'unit': '%'},
               {'label': 'Maximum observed drawdown', 'value': drawdown(values), 'unit': '%'}]
    for s in symbols:
        values_s = [p[s] for p in prices]
        rows.append({'symbol': s, 'observations': len(prices), 'price_return_percent': round((values_s[-1]/values_s[0]-1)*100,4),
                     'annualized_volatility_percent': round(statistics.stdev(returns[s])*math.sqrt(252)*100,4),
                     'max_drawdown_percent': round(drawdown(values_s),4)})
    if n > 1:
        for i, s in enumerate(symbols):
            for other in symbols[i+1:]:
                sd = statistics.stdev(returns[s])*statistics.stdev(returns[other])
                rows.append({'pair': s+' / '+other, 'daily_return_correlation': round(statistics.covariance(returns[s],returns[other])/sd,6) if sd else None})
    assumptions += ['Volatility uses sample standard deviation of simple daily returns; drawdown uses observed closes.',
                    'The daily 5% quantile is a historical return threshold, not a guaranteed future loss limit.']
    summary = 'Historical risk measured from %d common daily observations.' % len(prices)
elif kind == 'scenario':
    annual, shock = config['annual_return']/100, config['shock_percent']/100
    dates = future_dates()
    baseline = [investment*(1+annual)**(i/252) for i in range(horizon+1)]
    stressed = [v*(1+shock) for v in baseline]
    series = [{'label': 'Assumed growth', 'points': [point(d,v) for d,v in zip(dates,baseline)]},
              {'label': 'Immediate shock + assumed growth', 'points': [point(d,v) for d,v in zip(dates,stressed)]}]
    metrics = [{'label': 'Baseline ending value', 'value': baseline[-1], 'unit': 'USD'},
               {'label': 'Shocked ending value', 'value': stressed[-1], 'unit': 'USD'},
               {'label': 'Difference from baseline', 'value': stressed[-1]-baseline[-1], 'unit': 'USD'}]
    rows = [{'symbol': s, 'observed_close_usd': prices[-1][s], 'assumed_fractional_shares': investment/n/prices[-1][s],
             'shocked_price_usd': prices[-1][s]*(1+shock), 'ending_position_usd': stressed[-1]/n} for s in symbols]
    assumptions += ['User assumptions: annual growth %.2f%% and immediate uniform price shock %.2f%%.' % (annual*100,shock*100),
                    'Annual return compounds geometrically over horizon/252 years. Shock occurs at day zero.',
                    'Future dates skip weekends only. All positions share the user-assumed return and shock.']
    warnings += ['This is arithmetic under user assumptions, not a prediction derived from market data.']
    summary = 'User-defined what-if scenario over %d future observations.' % horizon
else:
    raise ValueError('Unsupported preset')
result = {'summary': summary, 'metrics': metrics, 'rows': rows, 'series': series,
          'assumptions': assumptions, 'warnings': warnings}
with open('/home/user/result.json','w') as f:
    json.dump(result, f, allow_nan=False)
print('Analysis complete: '+summary)
'''

PYTHON_EXAMPLE = '''import json, statistics
data = json.load(open('/home/user/data.json'))
rows = []
for symbol in data['symbols']:
    closes = [row[symbol] for row in data['prices']]
    rows.append({'symbol': symbol, 'mean_close_usd': statistics.mean(closes),
                 'first_close_usd': closes[0], 'last_close_usd': closes[-1]})
result = {'summary': 'Mean and first/last observed daily closes.', 'rows': rows,
          'metrics': [], 'series': [],
          'assumptions': ['Arithmetic mean of split-adjusted IEX daily closes; no missing dates filled.'],
          'warnings': ['Descriptive history, not a price forecast.']}
json.dump(result, open('/home/user/result.json', 'w'), allow_nan=False)
print('Done')
'''
