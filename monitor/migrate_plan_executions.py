"""
历史交易 → 计划执行实例迁移。

匹配规则保持保守且可解释：
- 仅处理 action='buy' 且 plan_execution_id IS NULL 的交易；
- ETF 代码必须相同；
- 交易日期必须处于 scheduled_date ~ window_end；
- 只有恰好一个候选实例时才自动关联；
- 无候选或多候选均保留 unclassified，不做猜测。

默认只预览；显式传 --apply 才写入。写入只改变 plan_execution_id 和
execution_type，不修改任何交易、现金、持仓或成本事实。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime

from monitor import database as db
from monitor import plan_execution_service
from monitor.config import MONITOR_DIR

DB_PATH = MONITOR_DIR / "monitor.db"


def preview_legacy_trade_migration() -> dict:
    with db.get_conn() as conn:
        trades = conn.execute(
            "SELECT * FROM trade_logs"
            " WHERE action='buy' AND plan_execution_id IS NULL"
            " ORDER BY date,id"
        ).fetchall()
        executions = conn.execute(
            "SELECT * FROM plan_execution ORDER BY scheduled_date,id"
        ).fetchall()

    matches = []
    unmatched = []
    ambiguous = []
    execution_rows = [dict(row) for row in executions]
    for raw_trade in trades:
        trade = dict(raw_trade)
        candidates = [
            execution for execution in execution_rows
            if execution["code"] == trade["code"]
            and execution["scheduled_date"] <= trade["date"] <= execution["window_end"]
        ]
        item = {
            "trade_id": trade["id"],
            "date": trade["date"],
            "code": trade["code"],
            "amount": trade["net_amount"],
            "candidate_execution_ids": [row["id"] for row in candidates],
        }
        if len(candidates) == 1:
            execution = candidates[0]
            item.update({
                "plan_execution_id": execution["id"],
                "scheduled_date": execution["scheduled_date"],
                "window_end": execution["window_end"],
                "planned_amount": execution["suggested_amount"],
            })
            matches.append(item)
        elif candidates:
            ambiguous.append(item)
        else:
            unmatched.append(item)

    lifecycle = preview_lifecycle_migration()
    amount_changes = preview_plan_amount_migration()
    return {
        "matched_count": len(matches),
        "unmatched_count": len(unmatched),
        "ambiguous_count": len(ambiguous),
        "lifecycle_change_count": lifecycle["change_count"],
        "first_execution_dates": lifecycle["first_execution_dates"],
        "lifecycle_changes": lifecycle["changes"],
        "amount_change_count": len(amount_changes),
        "amount_changes": amount_changes,
        "matches": matches,
        "unmatched": unmatched,
        "ambiguous": ambiguous,
    }


def preview_plan_amount_migration() -> list[dict]:
    """预览计划投入封顶和非计划交易过滤带来的 actual_amount 修正。"""
    changes = []
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT e.id,e.code,e.scheduled_date,e.suggested_amount,e.actual_amount,"
            " COALESCE(SUM(CASE WHEN t.action='buy' AND t.execution_type IN"
            " ('scheduled_dca','enhanced_dca') THEN t.net_amount ELSE 0 END),0)"
            " AS eligible_amount"
            " FROM plan_execution e"
            " LEFT JOIN trade_logs t ON t.plan_execution_id=e.id"
            " GROUP BY e.id ORDER BY e.scheduled_date,e.id"
        ).fetchall()
    for raw in rows:
        row = dict(raw)
        eligible = float(row["eligible_amount"] or 0)
        expected = round(eligible, 2)
        if abs(expected - float(row["actual_amount"] or 0)) > 0.005:
            changes.append({
                "execution_id": row["id"],
                "code": row["code"],
                "scheduled_date": row["scheduled_date"],
                "old_actual_amount": row["actual_amount"],
                "new_actual_amount": expected,
                "extra_amount": round(max(
                    0.0, eligible - float(row["suggested_amount"] or 0)
                ), 2),
            })
    return changes


def preview_lifecycle_migration() -> dict:
    """预览首次正式投入起点会带来的实例生命周期变化。"""
    first_dates = plan_execution_service.first_execution_dates()
    changes = []
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT id,code,scheduled_date,window_end,status,lifecycle_status"
            " FROM plan_execution ORDER BY scheduled_date,id"
        ).fetchall()
    for raw in rows:
        row = dict(raw)
        first_date = first_dates.get(row["code"])
        started = first_date is not None and row["window_end"] >= first_date.isoformat()
        lifecycle = "active" if started else "not_started"
        status = row["status"]
        if not started:
            status = "not_started"
        elif status == "not_started":
            status = "pending"
        if lifecycle != row["lifecycle_status"] or status != row["status"]:
            changes.append({
                "execution_id": row["id"],
                "code": row["code"],
                "scheduled_date": row["scheduled_date"],
                "old_status": row["status"],
                "new_status": status,
                "old_lifecycle_status": row["lifecycle_status"],
                "new_lifecycle_status": lifecycle,
            })
    return {
        "change_count": len(changes),
        "first_execution_dates": {
            code: value.isoformat() for code, value in first_dates.items()
        },
        "changes": changes,
    }


def apply_legacy_trade_migration(create_backup: bool = True) -> dict:
    preview = preview_legacy_trade_migration()
    needs_write = bool(
        preview["matches"]
        or preview["lifecycle_changes"]
        or preview["amount_changes"]
    )
    backup_path = _backup_database() if create_backup and needs_write else None

    with db.get_conn() as conn:
        for match in preview["matches"]:
            conn.execute(
                "UPDATE trade_logs"
                " SET plan_execution_id=?,execution_type='scheduled_dca'"
                " WHERE id=? AND plan_execution_id IS NULL",
                (match["plan_execution_id"], match["trade_id"]),
            )

    first_dates = plan_execution_service.reconcile_execution_lifecycles()
    executions = plan_execution_service.list_execution_instances()
    for execution in executions:
        plan_execution_service.refresh_execution_status(execution["id"])

    return {
        **preview,
        "applied_count": len(preview["matches"]),
        "updated_execution_count": len(executions),
        "first_execution_dates": first_dates,
        "backup_path": backup_path,
    }


def _backup_database() -> str:
    backup_dir = MONITOR_DIR / "backup"
    backup_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    destination = backup_dir / f"before_plan_execution_migration_{stamp}.db"
    source = sqlite3.connect(DB_PATH)
    target = sqlite3.connect(destination)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return str(destination)


def _print_report(report: dict, applied: bool) -> None:
    mode = "已应用" if applied else "预览"
    print(f"历史交易迁移{mode}")
    print(
        f"可唯一匹配 {report['matched_count']} 笔，"
        f"无候选 {report['unmatched_count']} 笔，"
        f"多候选 {report['ambiguous_count']} 笔"
    )
    print(f"生命周期待修正 {report.get('lifecycle_change_count', 0)} 个实例")
    print(f"计划投入金额待修正 {report.get('amount_change_count', 0)} 个实例")
    for item in report["matches"]:
        print(
            f"  交易#{item['trade_id']} {item['date']} {item['code']} "
            f"{item['amount']:.2f} -> 实例#{item['plan_execution_id']} "
            f"({item['scheduled_date']})"
        )
    for item in report["unmatched"]:
        print(
            f"  保留未分类：交易#{item['trade_id']} {item['date']} "
            f"{item['code']} {item['amount']:.2f}"
        )
    if applied and report.get("backup_path"):
        print(f"迁移前备份：{report['backup_path']}")


def main() -> None:
    db.migrate()
    parser = argparse.ArgumentParser(description="迁移历史交易的计划实例关联")
    parser.add_argument(
        "--apply", action="store_true",
        help="实际写入；不传时只输出迁移预览",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="用 JSON 输出结果",
    )
    args = parser.parse_args()
    report = (
        apply_legacy_trade_migration()
        if args.apply else preview_legacy_trade_migration()
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_report(report, applied=args.apply)


if __name__ == "__main__":
    main()
