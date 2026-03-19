#!/usr/bin/env python3
"""Generate data.json for Mighty Trading Dashboard.

Fetches FX trading data from 4 Google Sheets books and RevenueCat metrics.
"""

import json
import subprocess
import sys
import os
from datetime import datetime, date, timedelta

OUTPUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'public', 'data.json')

BOOKS = [
    {
        "name": "AnM/RWD",
        "sheet_id": "1Rq5Z_9SfXVKtwTfelX0En-_ubWBxgC07Oa1tXczxYTI",
        "months": ["January 2026", "February 2026", "March 2026"],
    },
    {
        "name": "AnM/UL",
        "sheet_id": "1Eehoi0GRg60K-XC7fZfs_S9XuC16ezX-AxVWMohpcro",
        "months": ["January 2026", "February 2026", "March 2026"],
    },
    {
        "name": "Mighty",
        "sheet_id": "19elvliCXcFoyblaLzb-aTv_Gq_4hTRiC7BOL05k7VZo",
        "months": ["January 2026", "February 2026", "March 2026"],
    },
    {
        "name": "AnM/SendBuddy",
        "sheet_id": "11USEMxK8QoF3SkIU-4-CviRk4lB0xzEAQc7jVo6dt4E",
        "months": ["March 2026"],
    },
]


def run_cmd(cmd, timeout=30):
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=timeout
        )
        if result.returncode != 0 and result.stderr:
            print("  CMD stderr: %s" % result.stderr[:200], file=sys.stderr)
        return result.stdout.strip()
    except Exception as e:
        print("  Warning: Command failed: %s" % e, file=sys.stderr)
        return ""


def parse_currency(val):
    if not val or str(val).strip() in ('#DIV/0!', '#REF!', '#VALUE!', '#N/A', ''):
        return 0.0
    s = str(val).strip()
    negative = s.startswith('-')
    s = s.replace('$', '').replace(',', '').replace('-', '').strip()
    try:
        result = float(s)
        return -result if negative else result
    except (ValueError, TypeError):
        return 0.0


def parse_date(val):
    """Parse date string like '3/3/26' or '31/1/26' to date object.
    All sheets use d/m/yy format."""
    if not val:
        return None
    val = str(val).strip()
    # Try d/m/yy first (the format used in all these sheets)
    for fmt in ('%d/%m/%y', '%m/%d/%y', '%Y-%m-%d'):
        try:
            d = datetime.strptime(val, fmt).date()
            # Sanity check: should be in 2026
            if d.year == 2026:
                return d
        except ValueError:
            continue
    return None


def is_trade_row(row):
    """Check if a row is a trade data row (has a date in first column)."""
    if not row or len(row) < 2:
        return False
    first = str(row[0]).strip()
    if not first or '/' not in first:
        return False
    # Must parse as a valid date
    return parse_date(first) is not None


def fetch_sheet_data(sheet_id, tab, range_str="A1:T500"):
    cmd = 'GOG_ACCOUNT=ka@mighty.africa gog sheets get %s "%s!%s" --json' % (sheet_id, tab, range_str)
    raw = run_cmd(cmd)
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data.get('values', [])
    except json.JSONDecodeError:
        return []


def find_col(header_row, *names):
    """Find column index matching any of the given names (case-insensitive substring)."""
    for i, col in enumerate(header_row):
        col_lower = str(col).lower().strip()
        for name in names:
            if name in col_lower:
                return i
    return None


def safe_get(row, idx, default=''):
    """Safely get a value from a row by index."""
    if idx is not None and idx < len(row):
        return row[idx]
    return default


def process_book(book):
    print("Processing %s..." % book['name'])

    mtd_pl = 0.0
    ytd_pl = 0.0
    total_trades = 0
    mtd_trade_count = 0
    last_trade_date = None
    spreads = []
    daily_pl = {}

    today = date.today()

    for tab in book['months']:
        rows = fetch_sheet_data(book['sheet_id'], tab)
        if not rows:
            print("  No data for %s" % tab)
            continue

        # Find header row
        header_row = None
        header_idx = None
        for i, row in enumerate(rows):
            if row and any('Trade Date' in str(c) for c in row):
                header_row = row
                header_idx = i
                break

        if not header_row:
            print("  No header found in %s" % tab)
            continue

        net_pl_col = find_col(header_row, 'net pl', 'net p&l')
        gross_pl_col = find_col(header_row, 'gross pl', 'gross p&l')
        spread_col = find_col(header_row, '% spread')
        pl_col = net_pl_col if net_pl_col is not None else gross_pl_col

        if pl_col is None:
            print("  No P&L column in %s, headers: %s" % (tab, header_row))
            continue

        trade_count_this_tab = 0

        for row in rows[header_idx + 1:]:
            if not is_trade_row(row):
                continue

            trade_date = parse_date(row[0])
            if not trade_date:
                continue

            pl_value = parse_currency(safe_get(row, pl_col))
            spread_value = 0
            sv = str(safe_get(row, spread_col, '0')).replace('%', '').strip()
            try:
                spread_value = float(sv)
            except (ValueError, TypeError):
                spread_value = 0

            total_trades += 1
            trade_count_this_tab += 1
            ytd_pl += pl_value

            if trade_date > (last_trade_date or date.min):
                last_trade_date = trade_date

            if trade_date.month == today.month and trade_date.year == today.year:
                mtd_pl += pl_value
                mtd_trade_count += 1
                if spread_value != 0:
                    spreads.append(abs(spread_value))

                date_str = trade_date.isoformat()
                daily_pl[date_str] = daily_pl.get(date_str, 0) + pl_value

        print("  %s: PL col=%d, trades=%d" % (tab, pl_col, trade_count_this_tab))

    avg_margin = sum(spreads) / len(spreads) if spreads else 0

    return {
        "name": book['name'],
        "mtd_pl": round(mtd_pl, 2),
        "ytd_pl": round(ytd_pl, 2),
        "mtd_trade_count": mtd_trade_count,
        "total_trades": total_trades,
        "avg_margin": round(avg_margin, 2),
        "last_trade_date": last_trade_date.isoformat() if last_trade_date else None,
        "daily_pl": dict(sorted((k, round(v, 2)) for k, v in daily_pl.items())),
    }


def fetch_revenuecat():
    print("Fetching RevenueCat data...")
    # Try multiple invocation styles — mcporter needs the workspace CWD for config
    raw = ""
    for cmd in [
        'cd /Users/ayoakwm/.openclaw/workspace && mcporter call revenuecat.get-overview-metrics --project_id projd0bebddc',
        '/opt/homebrew/bin/mcporter call revenuecat.get-overview-metrics --project_id projd0bebddc',
    ]:
        raw = run_cmd(cmd, timeout=60)
        if raw and 'overview_metric' in raw:
            break

    metrics = {
        "mrr": 0,
        "active_subscriptions": 0,
        "active_users": 0,
        "revenue_28d": 0,
        "active_trials": 0,
        "new_customers_28d": 0,
    }

    if not raw:
        print("  Warning: no RevenueCat data returned")
        return metrics

    # Parse output like: overview_metric,mrr,MRR,Monthly Recurring Revenue,$,36,P28D,null,null
    field_map = {
        'mrr': 'mrr',
        'active_subscriptions': 'active_subscriptions',
        'active_users': 'active_users',
        'revenue': 'revenue_28d',
        'active_trials': 'active_trials',
        'new_customers': 'new_customers_28d',
    }

    for line in raw.split('\n'):
        line = line.strip()
        if not line.startswith('overview_metric,'):
            continue
        parts = line.split(',')
        if len(parts) < 6:
            continue
        metric_key = parts[1]  # e.g., 'mrr', 'active_subscriptions'
        if metric_key in field_map:
            try:
                metrics[field_map[metric_key]] = int(parts[5])
            except (ValueError, IndexError):
                pass

    print("  MRR=$%d, Subs=%d, Users=%d" % (metrics['mrr'], metrics['active_subscriptions'], metrics['active_users']))
    return metrics


def main():
    today = date.today()
    now = datetime.now()

    books_data = []
    total_mtd_pl = 0
    total_mtd_trades = 0
    total_ytd_pl = 0
    all_spreads = []
    all_daily_pl = {}

    for book in BOOKS:
        result = process_book(book)
        books_data.append(result)
        total_mtd_pl += result['mtd_pl']
        total_mtd_trades += result['mtd_trade_count']
        total_ytd_pl += result['ytd_pl']

        for d, pl in result['daily_pl'].items():
            all_daily_pl[d] = all_daily_pl.get(d, 0) + pl

        if result['avg_margin'] > 0:
            all_spreads.append(result['avg_margin'])

    avg_margin = sum(all_spreads) / len(all_spreads) if all_spreads else 0

    # $1M Tracker
    days_in_month = (date(today.year, today.month % 12 + 1, 1) - timedelta(days=1)).day if today.month < 12 else 31
    month_progress = today.day / days_in_month
    effective_months = (today.month - 1) + month_progress

    annual_target = 1_000_000
    monthly_target = annual_target / 12

    monthly_run_rate = total_ytd_pl / effective_months if effective_months > 0 else 0
    projected_annual = monthly_run_rate * 12

    current_month_pct = (total_mtd_pl / monthly_target * 100) if monthly_target > 0 else 0
    gap_to_monthly = monthly_target - total_mtd_pl
    on_track = total_mtd_pl >= (monthly_target * month_progress)

    # Weekly trend
    week_start = today
    while week_start.weekday() != 0:
        week_start -= timedelta(days=1)

    day_names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
    weekly_data = []
    for i in range(7):
        d = week_start + timedelta(days=i)
        d_str = d.isoformat()
        pl = all_daily_pl.get(d_str, 0)
        weekly_data.append({"day": day_names[i], "date": d_str, "pl": round(pl, 2)})

    # RevenueCat
    rc = fetch_revenuecat()

    output = {
        "generated_at": now.isoformat(),
        "date": today.isoformat(),
        "kpis": {
            "total_mtd_pl": round(total_mtd_pl, 2),
            "total_ytd_pl": round(total_ytd_pl, 2),
            "mtd_trade_count": total_mtd_trades,
            "avg_margin_pct": round(avg_margin, 2),
        },
        "books": books_data,
        "million_tracker": {
            "annual_target": annual_target,
            "monthly_target": round(monthly_target, 2),
            "ytd_pl": round(total_ytd_pl, 2),
            "mtd_pl": round(total_mtd_pl, 2),
            "monthly_run_rate": round(monthly_run_rate, 2),
            "projected_annual": round(projected_annual, 2),
            "gap_to_monthly": round(gap_to_monthly, 2),
            "current_month_pct": round(current_month_pct, 2),
            "on_track": on_track,
            "month_progress_pct": round(month_progress * 100, 1),
        },
        "weekly_trend": weekly_data,
        "bestday": {
            "mrr": rc['mrr'],
            "active_subscriptions": rc['active_subscriptions'],
            "active_users": rc['active_users'],
            "active_trials": rc['active_trials'],
            "revenue_28d": rc['revenue_28d'],
            "arr_projection": rc['mrr'] * 12,
            "new_customers_28d": rc['new_customers_28d'],
        },
    }

    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    with open(OUTPUT, 'w') as f:
        json.dump(output, f, indent=2)

    print("\nDone! Data written to %s" % OUTPUT)
    print("   Total MTD P&L: $%s" % "{:,.2f}".format(total_mtd_pl))
    print("   Total YTD P&L: $%s" % "{:,.2f}".format(total_ytd_pl))
    print("   MTD Trades: %d" % total_mtd_trades)
    print("   Bestday MRR: $%d" % rc['mrr'])


if __name__ == '__main__':
    main()
