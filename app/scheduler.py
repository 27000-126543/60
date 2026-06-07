import signal
import sys
import argparse
from datetime import datetime, date
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

from .database import config, init_db, get_db
from .utils import get_logger, ensure_directories, get_period_str
from .procurement import ProcurementService
from .depreciation import DepreciationService
from .inventory import InventoryService
from .report import ReportService, IdleAlertService
from .operation_log import OperationLogService

logger = get_logger('scheduler')


def job_fetch_procurement():
    """每日从采购系统抓取新购资产"""
    logger.info("=" * 60)
    logger.info("[定时任务] 开始执行：采购资产入库")
    try:
        result = ProcurementService.process_procurement_assets()
        logger.info(f"[定时任务] 采购入库完成：成功{result.get('success_count', 0)}条，"
                     f"失败{result.get('failed_count', 0)}条")
    except Exception as e:
        logger.error(f"[定时任务] 采购入库异常：{str(e)}", exc_info=True)


def job_calculate_depreciation():
    """每日计算折旧"""
    logger.info("=" * 60)
    logger.info("[定时任务] 开始执行：每日折旧计算")
    try:
        result = DepreciationService.calculate_daily_depreciation()
        logger.info(f"[定时任务] 折旧计算完成：处理{result.get('processed_count', 0)}条，"
                     f"总额{result.get('total_depreciation', 0):.2f}元")

        period = get_period_str(date.today())
        report_path = DepreciationService.generate_depreciation_detail_report(period)
        if report_path:
            logger.info(f"[定时任务] 折旧明细表已生成：{report_path}")
    except Exception as e:
        logger.error(f"[定时任务] 折旧计算异常：{str(e)}", exc_info=True)


def job_generate_inventory_tasks():
    """每月1号生成盘点任务"""
    logger.info("=" * 60)
    logger.info("[定时任务] 开始执行：月度盘点任务生成")
    try:
        result = InventoryService.generate_monthly_inventory_tasks()
        logger.info(f"[定时任务] 盘点任务生成完成：创建{result.get('tasks_created', 0)}个任务，"
                     f"覆盖{result.get('total_assets', 0)}项资产")
    except Exception as e:
        logger.error(f"[定时任务] 盘点任务生成异常：{str(e)}", exc_info=True)


def job_check_idle_alerts():
    """每日检查闲置率并触发预警"""
    logger.info("=" * 60)
    logger.info("[定时任务] 开始执行：闲置率检查预警")
    try:
        result = IdleAlertService.check_idle_rates_and_alert()
        alerts = result.get('alerts', [])
        if alerts:
            logger.warning(f"[定时任务] 发现{len(alerts)}项闲置预警：")
            for a in alerts:
                logger.warning(f"  - {a['category']}: 闲置率{a['idle_rate']*100:.2f}%，连续{a['consecutive']}个月")
        else:
            logger.info("[定时任务] 闲置率检查完成，无异常")
    except Exception as e:
        logger.error(f"[定时任务] 闲置率检查异常：{str(e)}", exc_info=True)


def job_generate_quarterly_report():
    """每季度首月生成季度报告"""
    logger.info("=" * 60)
    logger.info("[定时任务] 开始执行：季度统计报告生成")
    try:
        result = ReportService.generate_quarterly_report()
        if result.get('success'):
            logger.info(f"[定时任务] 季度报告生成完成：{result.get('report_no')}")
            if result.get('pdf_path'):
                logger.info(f"  PDF: {result.get('pdf_path')}")
            if result.get('excel_path'):
                logger.info(f"  Excel: {result.get('excel_path')}")
        else:
            logger.error(f"[定时任务] 季度报告生成失败：{result.get('error')}")
    except Exception as e:
        logger.error(f"[定时任务] 季度报告生成异常：{str(e)}", exc_info=True)


def setup_scheduler() -> BlockingScheduler:
    """配置并初始化调度器"""
    tz = config.get('scheduler', {}).get('timezone', 'Asia/Shanghai')
    scheduler = BlockingScheduler(timezone=tz)

    procurement_cfg = config.get('procurement', {})
    fetch_time = procurement_cfg.get('fetch_time', '02:00')
    fetch_h, fetch_m = map(int, fetch_time.split(':'))
    scheduler.add_job(
        job_fetch_procurement,
        trigger=CronTrigger(hour=fetch_h, minute=fetch_m, timezone=tz),
        id='daily_procurement',
        name='每日采购入库',
        replace_existing=True,
        misfire_grace_time=3600
    )
    logger.info(f"已注册定时任务：每日采购入库 @ {fetch_time}")

    dep_cfg = config.get('depreciation', {})
    dep_time = dep_cfg.get('calculate_time', '03:00')
    dep_h, dep_m = map(int, dep_time.split(':'))
    scheduler.add_job(
        job_calculate_depreciation,
        trigger=CronTrigger(hour=dep_h, minute=dep_m, timezone=tz),
        id='daily_depreciation',
        name='每日折旧计算',
        replace_existing=True,
        misfire_grace_time=3600
    )
    logger.info(f"已注册定时任务：每日折旧计算 @ {dep_time}")

    inv_cfg = config.get('inventory', {})
    inv_day = inv_cfg.get('generate_day', 1)
    inv_time = inv_cfg.get('generate_time', '01:00')
    inv_h, inv_m = map(int, inv_time.split(':'))
    scheduler.add_job(
        job_generate_inventory_tasks,
        trigger=CronTrigger(day=inv_day, hour=inv_h, minute=inv_m, timezone=tz),
        id='monthly_inventory',
        name='月度盘点任务生成',
        replace_existing=True,
        misfire_grace_time=86400
    )
    logger.info(f"已注册定时任务：月度盘点任务生成 @ 每月{inv_day}日 {inv_time}")

    scheduler.add_job(
        job_check_idle_alerts,
        trigger=CronTrigger(hour=5, minute=0, timezone=tz),
        id='daily_idle_check',
        name='每日闲置率检查',
        replace_existing=True,
        misfire_grace_time=3600
    )
    logger.info("已注册定时任务：每日闲置率检查 @ 05:00")

    report_cfg = config.get('report', {})
    report_months = report_cfg.get('quarterly_generate_month', [1, 4, 7, 10])
    report_day = report_cfg.get('quarterly_generate_day', 1)
    report_time = report_cfg.get('quarterly_generate_time', '06:00')
    report_h, report_m = map(int, report_time.split(':'))
    scheduler.add_job(
        job_generate_quarterly_report,
        trigger=CronTrigger(month=report_months, day=report_day, hour=report_h, minute=report_m, timezone=tz),
        id='quarterly_report',
        name='季度统计报告',
        replace_existing=True,
        misfire_grace_time=86400
    )
    logger.info(f"已注册定时任务：季度统计报告 @ {report_months}月{report_day}日 {report_time}")

    return scheduler


def run_scheduler():
    """启动调度器"""
    logger.info("=" * 70)
    logger.info("企业级固定资产全生命周期自动化管理系统启动")
    logger.info("=" * 70)

    ensure_directories()
    init_db()
    logger.info("数据库初始化完成")

    scheduler = setup_scheduler()

    def signal_handler(signum, frame):
        logger.info(f"收到信号 {signum}，正在停止调度器...")
        scheduler.shutdown(wait=False)
        logger.info("调度器已停止，系统退出")
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    logger.info("调度器已启动，等待任务执行...")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("系统已安全退出")


def run_once(job_name: str):
    """立即执行一次指定任务（用于手动触发）"""
    ensure_directories()
    init_db()

    job_map = {
        'procurement': job_fetch_procurement,
        'depreciation': job_calculate_depreciation,
        'inventory': job_generate_inventory_tasks,
        'idle_check': job_check_idle_alerts,
        'quarterly_report': job_generate_quarterly_report
    }

    if job_name not in job_map:
        print(f"未知任务: {job_name}")
        print(f"可用任务: {', '.join(job_map.keys())}")
        sys.exit(1)

    logger.info(f"手动执行任务: {job_name}")
    job_map[job_name]()
    logger.info("任务执行完成")


def main():
    parser = argparse.ArgumentParser(description='企业级固定资产全生命周期自动化管理系统')
    subparsers = parser.add_subparsers(dest='command', help='可用命令')

    subparsers.add_parser('start', help='启动定时任务调度服务')
    run_parser = subparsers.add_parser('run', help='立即执行一次指定任务')
    run_parser.add_argument('job', choices=['procurement', 'depreciation', 'inventory',
                                            'idle_check', 'quarterly_report'],
                            help='要执行的任务名称')
    subparsers.add_parser('init', help='初始化数据库和目录')

    args = parser.parse_args()

    if args.command == 'start':
        run_scheduler()
    elif args.command == 'run':
        run_once(args.job)
    elif args.command == 'init':
        ensure_directories()
        init_db()
        logger.info("系统初始化完成")
    else:
        parser.print_help()
